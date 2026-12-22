import asyncio
from datetime import datetime, timezone

import pytest

from src import config
from src.clients import BoardFetchResult
from src.pipeline import (
    AtsJobsPipeline,
    InputError,
    passes_filters,
    resolve_input,
    select_boards,
)

NOW = datetime(2026, 12, 23, 1, 0, 0, tzinfo=timezone.utc)

DB = {
    "boards": [
        {"ats": "greenhouse", "token": "acme", "company": "Acme", "industry": "Tech", "jobCount": 100, "lastVerified": "2026-12-23"},
        {"ats": "ashby", "token": "beta", "company": "Beta", "industry": "AI", "jobCount": 50, "lastVerified": "2026-12-23"},
        {"ats": "lever", "token": "gamma", "company": "Gamma", "industry": "Tech", "jobCount": 20, "lastVerified": "2026-12-23"},
    ]
}


def gh_job(i, **overrides):
    job = {
        "id": i,
        "title": "Software Engineer",
        "absolute_url": f"https://boards.greenhouse.io/acme/jobs/{i}",
        "location": {"name": "Remote - US"},
        "company_name": "Acme",
        "first_published": "2026-12-20T10:00:00Z",
        "updated_at": "2026-12-20T10:00:00Z",
        "content": "&lt;p&gt;0-1 years of experience required.&lt;/p&gt;",
        "departments": [{"name": "Engineering"}],
    }
    job.update(overrides)
    return job


def ashby_job(i, **overrides):
    job = {
        "id": f"ashby-{i}",
        "title": "Senior Data Scientist",
        "location": "New York, NY",
        "isListed": True,
        "isRemote": False,
        "workplaceType": "Hybrid",
        "employmentType": "FullTime",
        "publishedAt": "2026-12-18T00:00:00.000Z",
        "jobUrl": f"https://jobs.ashbyhq.com/beta/{i}",
        "descriptionPlain": "Minimum 5 years of experience. Salary is $150,000 - $180,000 per year.",
        "compensation": {
            "compensationTierSummary": "$150K – $180K",
            "scrapeableCompensationSalarySummary": "$150K - $180K",
            "summaryComponents": [
                {"compensationType": "Salary", "interval": "1 YEAR", "currencyCode": "USD", "minValue": 150000, "maxValue": 180000}
            ],
        },
    }
    job.update(overrides)
    return job


def lever_job(i, **overrides):
    job = {
        "id": f"lever-{i}",
        "text": "Junior Product Designer",
        "hostedUrl": f"https://jobs.lever.co/gamma/{i}",
        "categories": {"location": "Berlin, Germany", "department": "Design", "team": "Design", "commitment": "Full-time"},
        "createdAt": 1798000000000,
        "workplaceType": "hybrid",
        "descriptionPlain": "Entry level role. No experience required.",
        "salaryRange": None,
    }
    job.update(overrides)
    return job


class FakeClient:
    def __init__(self, payloads):
        self.payloads = payloads
        self.calls = []
        self.closed = False

    def fetch_board(self, ats, token, include_content=False):
        self.calls.append((ats, token, include_content))
        payload = self.payloads.get((ats, token))
        if payload is None:
            return BoardFetchResult(ats=ats, token=token, ok=False, error="HTTP 404", status_code=404)
        if isinstance(payload, Exception):
            return BoardFetchResult(ats=ats, token=token, ok=False, error=f"HTTP 503", status_code=503)
        return BoardFetchResult(ats=ats, token=token, ok=True, jobs=list(payload), status_code=200)


class Harness:
    """In-memory push_record / kv_get / kv_set callbacks."""

    def __init__(self):
        self.rows = []
        self.kv = {}

    async def push(self, record):
        self.rows.append(record)

    async def get(self, key):
        import copy

        return copy.deepcopy(self.kv.get(key))

    async def set(self, key, value):
        self.kv[key] = value


def run_pipeline(inp_raw, payloads, harness=None, plan=None, now=NOW, db=DB):
    harness = harness or Harness()
    inp = resolve_input(inp_raw)
    client = FakeClient(payloads)
    pipeline = AtsJobsPipeline(
        inp,
        push_record=harness.push,
        kv_get=harness.get,
        kv_set=harness.set,
        client=client,
        boards_db=db,
        plan=plan or {"tier": "local", "isFreeTier": False},
        now=now,
    )
    summary = asyncio.run(pipeline.run())
    return summary, harness


# --------------------------------------------------------------------------- #
# resolve_input
# --------------------------------------------------------------------------- #
def test_resolve_input_defaults():
    inp = resolve_input({})
    assert inp["ats"] == ["greenhouse", "lever", "ashby"]
    assert inp["mode"] == "search"
    assert inp["firstRunMode"] == "emitAll"
    assert inp["boards"] == []
    assert inp["maxBoards"] == config.DEFAULT_MAX_BOARDS
    assert inp["includeDescription"] is False
    assert inp["maxResults"] == config.DEFAULT_MAX_RESULTS
    assert inp["freeTierMaxResults"] == 20
    assert inp["webhookUrl"] == ""
    assert inp["snapshotKey"] == "ats-jobs-watch-state"
    assert inp["experienceLevels"] == [] and inp["maxYearsRequired"] is None


def test_resolve_input_normalises_boards():
    inp = resolve_input({"boards": ["greenhouse:stripe", "ashby/openai", "  lever:spotify  ", "Linear"]})
    assert inp["boards"] == ["greenhouse:stripe", "ashby:openai", "lever:spotify", "Linear"]


@pytest.mark.parametrize(
    "raw",
    [
        {"ats": ["workday"]},
        {"mode": "crawl"},
        {"firstRunMode": "never"},
        {"experienceLevels": ["wizard"]},
        {"snapshotKey": "bad key!"},
        {"webhookUrl": "http://example.com/hook"},
        {"webhookUrl": "https://127.0.0.1/hook"},
        {"boards": ["workday:acme"]},
        {"boards": ["greenhouse:../evil"]},
    ],
)
def test_resolve_input_rejects_bad_values(raw):
    with pytest.raises(InputError):
        resolve_input(raw)


def test_resolve_input_clamps_numbers():
    inp = resolve_input({"maxResults": 99999, "freeTierMaxResults": 9999, "maxBoards": 99999, "maxYearsRequired": 99})
    assert inp["maxResults"] == config.MAX_RESULTS_LIMIT
    assert inp["freeTierMaxResults"] == config.MAX_FREE_TIER_CAP
    assert inp["maxBoards"] == config.MAX_MAX_BOARDS
    assert inp["maxYearsRequired"] == 30


# --------------------------------------------------------------------------- #
# select_boards
# --------------------------------------------------------------------------- #
def test_select_boards_from_db_respects_ats_and_max_boards():
    inp = resolve_input({"ats": ["greenhouse", "ashby"], "maxBoards": 1})
    boards = select_boards(inp, DB)
    assert [(b["ats"], b["token"]) for b in boards] == [("greenhouse", "acme")]

    inp_all = resolve_input({"ats": ["greenhouse", "ashby"], "maxBoards": 0})
    boards_all = select_boards(inp_all, DB)
    assert [(b["ats"], b["token"]) for b in boards_all] == [("greenhouse", "acme"), ("ashby", "beta")]


def test_select_boards_explicit_list_ignores_max_boards():
    inp = resolve_input({"boards": ["greenhouse:acme", "ashby:beta"], "maxBoards": 1})
    boards = select_boards(inp, DB)
    assert [(b["ats"], b["token"]) for b in boards] == [("greenhouse", "acme"), ("ashby", "beta")]
    assert boards[0]["company"] == "Acme"


def test_select_boards_bare_token_lookup():
    inp = resolve_input({"boards": ["acme"]})
    boards = select_boards(inp, DB)
    assert boards[0]["ats"] == "greenhouse" and boards[0]["token"] == "acme"


def test_select_boards_bare_token_unknown_raises():
    inp = resolve_input({"boards": ["unknownco"]})
    with pytest.raises(InputError):
        select_boards(inp, DB)


# --------------------------------------------------------------------------- #
# passes_filters
# --------------------------------------------------------------------------- #
def make_rec(**overrides):
    rec = {
        "recordId": "greenhouse:acme:1", "id": "1", "ats": "greenhouse", "boardToken": "acme", "company": "Acme",
        "title": "Software Engineer", "url": "https://x/1", "location": "Remote - US", "isRemote": True,
        "workplaceType": "remote", "department": "Engineering", "team": None, "employmentType": "Full-time",
        "postedAt": "2026-12-20T10:00:00Z", "updatedAt": None, "descriptionText": "0-1 years of experience required.",
        "experienceLevel": "entry", "minYearsRequired": 0, "maxYearsRequired": 1,
        "salaryMin": 100000, "salaryMax": 120000, "salaryCurrency": "USD", "salaryPeriod": "year",
        "salaryRaw": "USD 100,000 - 120,000", "salaryUsdMin": 100000, "salaryUsdMax": 120000,
        "salarySource": "description_text", "rawMetadata": {},
    }
    rec.update(overrides)
    return rec


def test_filter_keywords_or_and_phrases():
    inp = resolve_input({"keywords": ["software engineer", "nurse"]})
    assert passes_filters(make_rec(), inp, NOW)
    assert not passes_filters(make_rec(title="Accountant", descriptionText=None), inp, NOW)


def test_filter_exclude_keywords():
    inp = resolve_input({"excludeKeywords": ["php"]})
    assert passes_filters(make_rec(), inp, NOW)
    assert not passes_filters(make_rec(descriptionText="PHP developer wanted"), inp, NOW)


def test_filter_locations():
    inp = resolve_input({"locations": ["berlin", "remote"]})
    assert passes_filters(make_rec(), inp, NOW)
    assert not passes_filters(make_rec(location="Tokyo"), inp, NOW)


def test_filter_remote_only():
    inp = resolve_input({"remoteOnly": True})
    assert passes_filters(make_rec(), inp, NOW)
    assert not passes_filters(make_rec(isRemote=False, workplaceType="on-site"), inp, NOW)


def test_filter_experience_levels():
    inp = resolve_input({"experienceLevels": ["entry", "intern"]})
    assert passes_filters(make_rec(), inp, NOW)
    assert not passes_filters(make_rec(experienceLevel="senior", maxYearsRequired=None), inp, NOW)


def test_filter_max_years_required():
    inp = resolve_input({"maxYearsRequired": 1})
    assert passes_filters(make_rec(), inp, NOW)  # max 1 ≤ 1
    assert not passes_filters(make_rec(maxYearsRequired=3, experienceLevel="mid"), inp, NOW)
    # no explicit years → kept only when entry/intern
    assert passes_filters(make_rec(maxYearsRequired=None, experienceLevel="entry"), inp, NOW)
    assert not passes_filters(make_rec(maxYearsRequired=None, experienceLevel="senior"), inp, NOW)


def test_filter_salary_only_and_min_salary():
    assert passes_filters(make_rec(), resolve_input({"salaryOnly": True}), NOW)
    assert not passes_filters(make_rec(salaryMin=None, salaryMax=None), resolve_input({"salaryOnly": True}), NOW)
    inp = resolve_input({"minSalaryUsd": 110000})
    assert passes_filters(make_rec(), inp, NOW)  # top 120000 ≥ 110000
    assert not passes_filters(make_rec(salaryUsdMax=90000, salaryUsdMin=70000), inp, NOW)
    assert not passes_filters(make_rec(salaryUsdMax=None, salaryUsdMin=None), inp, NOW)


def test_filter_posted_within_days():
    inp = resolve_input({"postedWithinDays": 7})
    assert passes_filters(make_rec(), inp, NOW)  # 2026-12-20 is 3 days before 2026-12-23
    assert not passes_filters(make_rec(postedAt="2026-11-01T00:00:00Z"), inp, NOW)
    assert not passes_filters(make_rec(postedAt=None), inp, NOW)


# --------------------------------------------------------------------------- #
# Pipeline — search mode
# --------------------------------------------------------------------------- #
def test_search_run_emits_filtered_rows():
    payloads = {("greenhouse", "acme"): [gh_job(1), gh_job(2, title="Accountant", content="&lt;p&gt;5+ years tax experience&lt;/p&gt;")]}
    summary, harness = run_pipeline(
        {"mode": "search", "boards": ["greenhouse:acme"], "keywords": ["software"], "includeDescription": True},
        payloads,
    )
    assert len(harness.rows) == 1
    row = harness.rows[0]
    assert row["changeType"] == "SEARCH"
    assert row["title"] == "Software Engineer"
    assert row["experienceLevel"] == "entry" and row["maxYearsRequired"] == 1
    assert row["descriptionText"] == "0-1 years of experience required."
    assert summary["counts"]["jobsScanned"] == 2
    assert summary["counts"]["matched"] == 1
    assert summary["counts"]["recordsEmitted"] == 1
    assert summary["boards"]["fetchedOk"] == 1
    assert summary["chargeEvents"] == {"job-record": 1}


def test_search_respects_max_results_and_records_skipped():
    payloads = {("greenhouse", "acme"): [gh_job(i) for i in range(5)]}
    summary, harness = run_pipeline(
        {"mode": "search", "boards": ["greenhouse:acme"], "maxResults": 2, "includeDescription": True}, payloads
    )
    assert len(harness.rows) == 2
    assert summary["counts"]["matched"] == 5
    assert summary["counts"]["rowsSkippedByCap"] == 3


def test_free_plan_cap_applies_in_pipeline():
    payloads = {("greenhouse", "acme"): [gh_job(i) for i in range(30)]}
    summary, harness = run_pipeline(
        {"mode": "search", "boards": ["greenhouse:acme"], "maxResults": 100, "freeTierMaxResults": 20},
        payloads,
        plan={"tier": "free", "isFreeTier": True},
    )
    assert len(harness.rows) == 20
    assert summary["planLimits"]["freeTierCapApplied"] is True
    assert summary["planLimits"]["freeTierMaxResults"] == 20
    assert summary["counts"]["rowsSkippedByCap"] == 10


def test_paid_plan_not_capped():
    payloads = {("greenhouse", "acme"): [gh_job(i) for i in range(30)]}
    summary, harness = run_pipeline(
        {"mode": "search", "boards": ["greenhouse:acme"], "maxResults": 100, "freeTierMaxResults": 20},
        payloads,
        plan={"tier": "paid", "isFreeTier": False},
    )
    assert len(harness.rows) == 30
    assert summary["planLimits"]["freeTierCapApplied"] is False


def test_board_failure_recorded_not_fatal():
    payloads = {("greenhouse", "acme"): [gh_job(1)], ("ashby", "beta"): Exception("down")}
    summary, harness = run_pipeline(
        {"mode": "search", "boards": ["greenhouse:acme", "ashby:beta"], "includeDescription": True}, payloads
    )
    assert len(harness.rows) == 1
    assert summary["boards"]["requested"] == 2
    assert summary["boards"]["fetchedOk"] == 1
    assert summary["boards"]["failed"] == 1
    assert summary["boards"]["failedBoards"][0]["token"] == "beta"


def test_multi_ats_search():
    payloads = {
        ("greenhouse", "acme"): [gh_job(1)],
        ("ashby", "beta"): [ashby_job(1)],
        ("lever", "gamma"): [lever_job(1)],
    }
    summary, harness = run_pipeline(
        {"mode": "search", "boards": ["greenhouse:acme", "ashby:beta", "lever:gamma"], "includeDescription": True},
        payloads,
    )
    assert len(harness.rows) == 3
    levels = {r["ats"]: r["experienceLevel"] for r in harness.rows}
    assert levels == {"greenhouse": "entry", "ashby": "senior", "lever": "entry"}
    ashby = [r for r in harness.rows if r["ats"] == "ashby"][0]
    assert ashby["salarySource"] == "ashby_compensation" and ashby["salaryMax"] == 180000


# --------------------------------------------------------------------------- #
# Pipeline — watch mode
# --------------------------------------------------------------------------- #
def test_watch_emitall_then_delta_then_closed():
    payloads = {("greenhouse", "acme"): [gh_job(1), gh_job(2)]}
    base = {"mode": "watch", "boards": ["greenhouse:acme"], "includeDescription": True, "firstRunMode": "emitAll"}
    harness = Harness()

    # run 1: emitAll → both NEW
    s1, _ = run_pipeline(base, payloads, harness=harness, now=datetime(2026, 12, 23, 1, tzinfo=timezone.utc))
    assert [r["changeType"] for r in harness.rows] == ["NEW", "NEW"]
    assert s1["state"]["firstRun"] is True and s1["state"]["newRecords"] == 2
    assert s1["chargeEvents"] == {"job-record": 2}

    # run 2: no changes → nothing emitted
    harness.rows.clear()
    s2, _ = run_pipeline(base, payloads, harness=harness, now=datetime(2026, 12, 23, 2, tzinfo=timezone.utc))
    assert harness.rows == []
    assert s2["counts"]["unchanged"] == 2 and s2["state"]["firstRun"] is False

    # run 3: job 1 salary changes, job 2 disappears
    payloads2 = {
        ("greenhouse", "acme"): [
            gh_job(1, pay_input_ranges=[{"min_cents": 12000000, "max_cents": 15000000, "currency_type": "USD", "title": "Pay Range"}])
        ]
    }
    harness.rows.clear()
    s3, _ = run_pipeline(base, payloads2, harness=harness, now=datetime(2026, 12, 23, 3, tzinfo=timezone.utc))
    types = {r["recordId"]: r["changeType"] for r in harness.rows}
    assert types == {"greenhouse:acme:1": "UPDATED", "greenhouse:acme:2": "CLOSED"}
    updated = [r for r in harness.rows if r["changeType"] == "UPDATED"][0]
    assert set(updated["changedFields"]) == {
        "salaryMin", "salaryMax", "salaryCurrency", "salaryPeriod", "salaryRaw"
    }
    closed = [r for r in harness.rows if r["changeType"] == "CLOSED"][0]
    assert closed["closedAt"] == "2026-12-23T03:00:00Z"
    assert s3["chargeEvents"] == {"job-changed": 1, "job-closed": 1}
    assert len(harness.kv["ats-jobs-watch-state"]["records"]) == 1


def test_watch_first_run_baseline_emits_zero_rows():
    payloads = {("greenhouse", "acme"): [gh_job(1), gh_job(2)]}
    base = {"mode": "watch", "boards": ["greenhouse:acme"], "includeDescription": True, "firstRunMode": "baseline"}
    harness = Harness()
    s1, _ = run_pipeline(base, payloads, harness=harness)
    assert harness.rows == []
    assert s1["counts"]["recordsEmitted"] == 0
    assert s1["state"]["baselineMode"] is True
    assert s1["state"]["suppressedByBaseline"] == 2
    assert len(harness.kv["ats-jobs-watch-state"]["records"]) == 2
    assert s1["chargeEvents"] == {}

    # next run: one new job appears → only that one is NEW
    payloads2 = {("greenhouse", "acme"): [gh_job(1), gh_job(2), gh_job(3)]}
    s2, _ = run_pipeline(base, payloads2, harness=harness, now=datetime(2026, 12, 23, 5, tzinfo=timezone.utc))
    assert [r["recordId"] for r in harness.rows] == ["greenhouse:acme:3"]
    assert harness.rows[0]["changeType"] == "NEW"
    assert s2["state"]["firstRun"] is False


def test_watch_failed_board_does_not_close_jobs():
    payloads = {("greenhouse", "acme"): [gh_job(1)]}
    base = {"mode": "watch", "boards": ["greenhouse:acme"], "includeDescription": True}
    harness = Harness()
    run_pipeline(base, payloads, harness=harness)
    harness.rows.clear()
    s2, _ = run_pipeline(base, {("greenhouse", "acme"): Exception("down")}, harness=harness, now=datetime(2026, 12, 23, 5, tzinfo=timezone.utc))
    assert harness.rows == []
    assert s2["counts"]["closed"] == 0
    assert "greenhouse:acme:1" in harness.kv["ats-jobs-watch-state"]["records"]


def test_watch_uses_separate_snapshot_key():
    payloads = {("greenhouse", "acme"): [gh_job(1)]}
    harness = Harness()
    run_pipeline({"mode": "watch", "boards": ["greenhouse:acme"], "snapshotKey": "watch-a"}, payloads, harness=harness)
    assert "watch-a" in harness.kv and config.DEFAULT_SNAPSHOT_KEY not in harness.kv


def test_watch_webhook_payload_sent_and_redacted(monkeypatch):
    captured = {}

    def fake_post(url, payload, **kwargs):
        captured["url"] = url
        captured["payload"] = payload
        return {"ok": True, "statusCode": 200, "error": None}

    monkeypatch.setattr("src.pipeline.post_webhook", fake_post)
    payloads = {("greenhouse", "acme"): [gh_job(1)]}
    summary, harness = run_pipeline(
        {
            "mode": "watch",
            "boards": ["greenhouse:acme"],
            "webhookUrl": "https://hooks.slack.com/services/T/B/secret-token",
            "includeDescription": True,
        },
        payloads,
    )
    assert captured["url"].endswith("/secret-token")
    assert "text" in captured["payload"]
    assert summary["notification"]["ok"] is True
    assert summary["notification"]["urlRedacted"] == "https://hooks.slack.com/[redacted]"
    assert "secret-token" not in str(summary)


def test_search_with_empty_board_selection_warns():
    summary, harness = run_pipeline({"mode": "search", "ats": ["lever"], "boards": ["greenhouse:acme"]}, {})
    assert harness.rows == []
    assert summary["boards"]["requested"] == 0
    assert summary["warnings"]


# --------------------------------------------------------------------------- #
# v1.1.0 — board selection strategies & new filters
# --------------------------------------------------------------------------- #
def big_db(n=30):
    kinds = ["greenhouse", "ashby", "lever"]
    boards = []
    for i in range(n):
        boards.append(
            {
                "ats": kinds[i % 3],
                "token": f"co{i}",
                "company": f"Co{i}",
                "industry": "AI / Machine Learning" if i % 2 == 0 else "SaaS / B2B Software",
                "jobCount": 1000 - i,
                "lastVerified": "2026-12-23",
            }
        )
    return {"boards": boards}


def test_select_boards_industries_and_min_job_count():
    inp = resolve_input({"industries": ["ai / machine learning"], "minJobCount": 990})
    boards = select_boards(inp, big_db(30))
    assert [b["token"] for b in boards] == ["co0", "co2", "co4", "co6", "co8", "co10"]
    assert boards == sorted(boards, key=lambda b: -b["jobCount"])


def test_select_boards_board_sort_random_is_deterministic_and_seeded():
    inp = resolve_input({"boardSort": "random", "boardSeed": 7, "maxBoards": 8})
    first = [b["token"] for b in select_boards(inp, big_db(30))]
    again = [b["token"] for b in select_boards(inp, big_db(30))]
    assert first == again and len(first) == 8
    assert first != [b["token"] for b in select_boards(resolve_input({"maxBoards": 8}), big_db(30))]
    other = [b["token"] for b in select_boards(resolve_input({"boardSort": "random", "boardSeed": 8, "maxBoards": 8}), big_db(30))]
    assert other != first


def test_select_boards_balanced_mixes_ats():
    inp = resolve_input({"boardSort": "balanced", "maxBoards": 12})
    boards = select_boards(inp, big_db(30))
    ats_counts = {a: sum(1 for b in boards if b["ats"] == a) for a in ("greenhouse", "ashby", "lever")}
    # 12 boards → greenhouse 7, ashby 3, lever 2 by the 12:5:3 weights
    assert ats_counts == {"greenhouse": 7, "ashby": 3, "lever": 2}


def test_select_boards_max_lever_boards_cap():
    db = {"boards": [{"ats": "lever", "token": f"lv{i}", "company": f"L{i}", "industry": "Tech", "jobCount": 100 - i, "lastVerified": "2026-12-23"} for i in range(20)]}
    boards = select_boards(resolve_input({"maxLeverBoards": 5}), db)
    assert len(boards) == 5
    assert len(select_boards(resolve_input({"maxLeverBoards": 0}), db)) == 20  # 0 = no cap
    # balanced also respects the cap
    balanced = select_boards(resolve_input({"boardSort": "balanced", "maxLeverBoards": 4}), db)
    assert len(balanced) == 4


def test_filter_visa_friendly_only():
    inp = resolve_input({"visaFriendlyOnly": True})
    assert passes_filters(make_rec(visaSponsorship="sponsored"), inp, NOW)
    assert not passes_filters(make_rec(visaSponsorship="no_sponsorship"), inp, NOW)
    assert not passes_filters(make_rec(visaSponsorship="us_citizen_only"), inp, NOW)
    assert not passes_filters(make_rec(visaSponsorship="unknown"), inp, NOW)


def test_filter_role_categories():
    inp = resolve_input({"roleCategories": ["engineering", "data_ml"]})
    assert passes_filters(make_rec(roleCategory="engineering"), inp, NOW)
    assert passes_filters(make_rec(roleCategory="data_ml"), inp, NOW)
    assert not passes_filters(make_rec(roleCategory="sales_gtm"), inp, NOW)
    assert not passes_filters(make_rec(roleCategory=None), inp, NOW)


# --------------------------------------------------------------------------- #
# v1.1.0 — pipeline: lazy deep pass, rejection counts, early stop
# --------------------------------------------------------------------------- #
def test_pipeline_emitted_rows_are_deeply_enriched_without_deep_filters():
    job = ashby_job(
        1,
        descriptionPlain="Minimum 5 years of experience. Python, Kubernetes and AWS. Visa sponsorship available. Salary is $150,000 - $180,000 per year.",
        compensation={},
    )
    payloads = {("ashby", "beta"): [job]}
    summary, harness = run_pipeline(
        {"mode": "search", "boards": ["ashby:beta"], "keywords": ["data scientist"]}, payloads
    )
    assert len(harness.rows) == 1
    row = harness.rows[0]
    # every deep field is filled for an emitted row even though no deep filter ran
    assert row["experienceLevel"] == "senior" and row["minYearsRequired"] == 5
    assert row["salarySource"] == "description_text" and row["salaryMin"] == 150000
    assert {"python", "kubernetes", "aws"} <= set(row["skills"])
    assert row["visaSponsorship"] == "sponsored"
    assert row["roleCategory"] == "data_ml"
    assert row["boardUrl"] == "https://jobs.ashbyhq.com/beta"
    assert summary["preset"]["name"] == "custom"
    assert summary["earlyStop"]["enabled"] is False  # explicit board list → no early stop


def test_pipeline_filter_rejections_explain_zero_matches():
    payloads = {("greenhouse", "acme"): [gh_job(1), gh_job(2), gh_job(3)]}
    summary, harness = run_pipeline(
        {"mode": "search", "boards": ["greenhouse:acme"], "keywords": ["nurse"], "includeDescription": True}, payloads
    )
    assert harness.rows == []
    rejections = summary["counts"]["filterRejections"]
    assert rejections["keywords"] == 3
    assert rejections["remoteOnly"] == 0
    assert sum(rejections.values()) == 3


def test_pipeline_rejections_count_each_filter():
    payloads = {("greenhouse", "acme"): [gh_job(1), gh_job(2, location={"name": "Tokyo"})]}
    summary, _harness = run_pipeline(
        {"mode": "search", "boards": ["greenhouse:acme"], "remoteOnly": True, "includeDescription": True}, payloads
    )
    assert summary["counts"]["filterRejections"]["remoteOnly"] == 1
    assert summary["counts"]["matched"] == 1


def test_pipeline_early_stop_triggers_for_cheap_search_run():
    db = big_db(30)
    payloads = {}
    for i in range(30):
        ats = ["greenhouse", "ashby", "lever"][i % 3]
        if ats == "greenhouse":
            payloads[(ats, f"co{i}")] = [gh_job(i)]
        elif ats == "ashby":
            payloads[(ats, f"co{i}")] = [ashby_job(i)]
        else:
            payloads[(ats, f"co{i}")] = [lever_job(i)]
    summary, harness = run_pipeline({"mode": "search", "maxResults": 5, "keywords": ["engineer", "scientist", "designer"]}, payloads, db=db)
    assert summary["earlyStop"]["enabled"] is True
    assert summary["earlyStop"]["triggered"] is True
    assert summary["earlyStop"]["minBoards"] == 25
    assert 25 <= summary["boards"]["processed"] <= 30
    assert summary["boards"]["skippedByEarlyStop"] == 30 - summary["boards"]["processed"]
    assert len(harness.rows) == 5
    assert summary["boards"]["byAts"] == {"greenhouse": 10, "ashby": 10, "lever": 10}


def test_pipeline_early_stop_disabled_in_watch_mode_and_with_deep_filters():
    db = big_db(30)
    payloads = {}
    for i in range(30):
        ats = ["greenhouse", "ashby", "lever"][i % 3]
        payloads[(ats, f"co{i}")] = [gh_job(i)] if ats == "greenhouse" else ([ashby_job(i)] if ats == "ashby" else [lever_job(i)])
    watch_summary, _ = run_pipeline({"mode": "watch", "firstRunMode": "baseline", "maxResults": 5}, payloads, db=db)
    assert watch_summary["earlyStop"]["enabled"] is False
    assert watch_summary["boards"]["processed"] == 30

    deep_summary, _ = run_pipeline({"mode": "search", "maxResults": 5, "experienceLevels": ["entry", "intern"]}, payloads, db=db)
    assert deep_summary["earlyStop"]["enabled"] is False
    assert deep_summary["boards"]["processed"] == 30


def test_pipeline_early_stop_can_be_turned_off():
    db = big_db(30)
    payloads = {}
    for i in range(30):
        ats = ["greenhouse", "ashby", "lever"][i % 3]
        payloads[(ats, f"co{i}")] = [gh_job(i)] if ats == "greenhouse" else ([ashby_job(i)] if ats == "ashby" else [lever_job(i)])
    summary, _ = run_pipeline({"mode": "search", "maxResults": 5, "earlyStop": False}, payloads, db=db)
    assert summary["earlyStop"]["enabled"] is False
    assert summary["boards"]["processed"] == 30


def test_pipeline_deep_filter_reads_description_text():
    # title says nothing; only the description marks this as entry level (Ashby)
    job = ashby_job(1, title="Data Scientist", descriptionPlain="This is an entry level role. No experience required.", compensation={})
    payloads = {("ashby", "beta"): [job, ashby_job(2, title="Senior Data Scientist", descriptionPlain="Minimum 8 years of experience.")]}
    summary, harness = run_pipeline(
        {"mode": "search", "boards": ["ashby:beta"], "experienceLevels": ["entry"], "maxYearsRequired": 1}, payloads
    )
    assert [r["id"] for r in harness.rows] == ["ashby-1"]
    assert harness.rows[0]["experienceLevel"] == "entry"
    assert summary["counts"]["filterRejections"]["experienceLevels"] == 1


def test_pipeline_visa_friendly_only_filter():
    job_sponsored = ashby_job(1, descriptionPlain="We offer visa sponsorship available for this role. Python.", compensation={})
    job_none = ashby_job(2, descriptionPlain="We are unable to offer visa sponsorship.", compensation={})
    payloads = {("ashby", "beta"): [job_sponsored, job_none]}
    summary, harness = run_pipeline(
        {"mode": "search", "boards": ["ashby:beta"], "visaFriendlyOnly": True}, payloads
    )
    assert [r["id"] for r in harness.rows] == ["ashby-1"]
    assert harness.rows[0]["visaSponsorship"] == "sponsored"
    assert "python" in harness.rows[0]["skills"]  # remaining deep parts filled for the emitted row
    assert summary["counts"]["filterRejections"]["visaFriendlyOnly"] == 1


def test_pipeline_salary_filter_fills_other_deep_fields_on_emitted_rows():
    job = ashby_job(1, compensation={}, descriptionPlain="Salary: $150,000 - $180,000 per year. Minimum 5 years of experience with Python and AWS.")
    payloads = {("ashby", "beta"): [job]}
    summary, harness = run_pipeline(
        {"mode": "search", "boards": ["ashby:beta"], "salaryOnly": True, "minSalaryUsd": 120000}, payloads
    )
    assert len(harness.rows) == 1
    row = harness.rows[0]
    assert row["salarySource"] == "description_text"
    assert row["experienceLevel"] == "senior" and row["minYearsRequired"] == 5
    assert set(row["skills"]) >= {"python", "aws"}
    assert row["visaSponsorship"] == "unknown"


def test_pipeline_preset_summary_and_selection_metadata():
    db = big_db(30)
    payloads = {(b["ats"], b["token"]): [gh_job(i)] if b["ats"] == "greenhouse" else ([ashby_job(i)] if b["ats"] == "ashby" else [lever_job(i)]) for i, b in enumerate(db["boards"])}
    summary, _ = run_pipeline({"preset": "ai_startup_jobs", "maxBoards": 20}, payloads, db=db)
    assert summary["preset"]["name"] == "ai_startup_jobs"
    assert "industries" in summary["preset"]["fields"]
    sel = summary["boards"]["selection"]
    assert sel["strategy"] == "largest"
    assert sel["industries"] == ["AI / Machine Learning"]
    assert sel["candidatesAfterBoardFilters"] == 15  # even-index boards, 20 of 30
    assert sel["leverBoardsSelected"] == 5
    assert summary["filters"]["roleCategories"] == ["engineering", "data_ml"]
