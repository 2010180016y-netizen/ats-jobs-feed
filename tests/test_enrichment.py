from datetime import datetime, timezone

import pytest

from src import config
from src.enrichment import (
    board_url,
    classify_role,
    extract_skills,
    extract_visa_sponsorship,
    is_fresh,
    posted_age_days,
)
from src.normalize import deepen_record, normalize_job

NOW = datetime(2026, 12, 23, 1, 0, 0, tzinfo=timezone.utc)


# --------------------------------------------------------------------------- #
# boardUrl
# --------------------------------------------------------------------------- #
def test_board_url_per_ats():
    assert board_url("greenhouse", "stripe") == "https://boards.greenhouse.io/stripe"
    assert board_url("lever", "palantir") == "https://jobs.lever.co/palantir"
    assert board_url("ashby", "linear") == "https://jobs.ashbyhq.com/linear"
    assert board_url("ashby", "mistral.ai") == "https://jobs.ashbyhq.com/mistral.ai"


def test_board_url_rejects_bad_input():
    assert board_url("workday", "acme") is None
    assert board_url("greenhouse", "../evil") is None
    assert board_url("greenhouse", None) is None


# --------------------------------------------------------------------------- #
# visaSponsorship
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "text, expected",
    [
        ("We are unable to offer visa sponsorship for this role.", "no_sponsorship"),
        ("Please note: no visa sponsorship is available.", "no_sponsorship"),
        ("We do not provide visa sponsorship.", "no_sponsorship"),
        ("This position does not offer visa sponsorship.", "no_sponsorship"),
        ("Applicants must be authorized to work without sponsorship.", "no_sponsorship"),
        ("Candidates requiring sponsorship will not be considered.", "no_sponsorship"),
        ("Unfortunately, we cannot sponsor visas.", "no_sponsorship"),
        ("Sponsorship is not available for this position.", "no_sponsorship"),
        ("Visa sponsorship available for this position.", "sponsored"),
        ("We sponsor H-1B visas.", "sponsored"),
        ("H1B sponsorship offered.", "sponsored"),
        ("We offer competitive salary and visa support.", "sponsored"),
        ("Must be a U.S. citizen. Active security clearance required.", "us_citizen_only"),
        ("U.S. Citizenship is required for this role.", "us_citizen_only"),
        ("This job is open to US citizens only.", "us_citizen_only"),
        ("Must be authorized to work in the United States.", "unknown"),
        # relocation / event sponsorship is not visa sponsorship
        ("We will sponsor you for relocation if you need to move for this role.", "unknown"),
        ("We manage third-party sponsorship offers and executive sponsors.", "unknown"),
        ("We offer health insurance and 401k.", "unknown"),
        (None, "unknown"),
        ("", "unknown"),
    ],
)
def test_visa_sponsorship_classification(text, expected):
    assert extract_visa_sponsorship(text) == expected


def test_visa_status_enum_matches_config():
    for status in ("sponsored", "no_sponsorship", "us_citizen_only", "unknown"):
        assert status in config.VISA_STATUSES


# --------------------------------------------------------------------------- #
# roleCategory
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "title, expected",
    [
        ("Software Engineer", "engineering"),
        ("Senior Backend Developer", "engineering"),
        ("Machine Learning Engineer", "data_ml"),
        ("Senior Data Scientist", "data_ml"),
        ("Data Engineer", "data_ml"),
        ("Analytics Engineer", "data_ml"),
        ("Product Manager", "product"),
        ("Group Product Manager", "product"),
        ("Product Designer", "design"),
        ("UX Researcher and Designer", "design"),
        ("Account Executive", "sales_gtm"),
        ("Sales Engineer", "sales_gtm"),
        ("Revenue Operations Manager", "sales_gtm"),
        ("Marketing Manager", "marketing"),
        ("Growth Lead", "marketing"),
        ("Operations Manager", "operations"),
        ("Chief of Staff", "operations"),
        ("Executive Assistant", "operations"),
        ("Technical Recruiter", "hr_recruiting"),
        ("People Operations Partner", "hr_recruiting"),
        ("Staff Accountant", "finance_legal"),
        ("Legal Counsel", "finance_legal"),
        ("Customer Success Manager", "support"),
        ("Technical Support Engineer", "support"),
        ("Registered Nurse", "other"),
    ],
)
def test_role_category_from_title(title, expected):
    assert classify_role(title) == expected


def test_role_category_department_fallback_and_other():
    assert classify_role("Member of Technical Staff", "Engineering") == "engineering"
    assert classify_role("Office Coordinator", None) == "operations"
    assert classify_role("", None, None) == "other"
    assert classify_role(None) == "other"


def test_role_categories_enum_is_complete():
    seen = {classify_role(t) for t in ("Software Engineer", "Data Scientist", "Product Manager", "Designer", "Sales Manager")}
    assert seen <= set(config.ROLE_CATEGORIES)
    assert len(config.ROLE_CATEGORIES) == 11


# --------------------------------------------------------------------------- #
# skills
# --------------------------------------------------------------------------- #
def test_skills_word_boundary_and_canonical_order():
    skills = extract_skills(
        "Senior Software Engineer",
        "We use Python, TypeScript, React, PostgreSQL, AWS, Kubernetes (k8s), Terraform, LLM, PyTorch. "
        "C++ and C# are a plus. Java, not JavaScript. Go to market with good ideas.",
    )
    assert "python" in skills and "typescript" in skills and "react" in skills
    assert "postgres" in skills and "aws" in skills and "kubernetes" in skills
    assert "terraform" in skills and "llm" in skills and "pytorch" in skills
    assert "java" in skills and "javascript" in skills
    assert "cpp" in skills and "csharp" in skills
    assert "go" not in skills  # "Go to market" is not the language
    # canonical order: python before typescript before react ...
    assert skills.index("python") < skills.index("typescript") < skills.index("react")


def test_skills_go_language_detected():
    assert "go" in extract_skills("Backend Engineer", "Experience building services in Go and Rust.")
    assert "go" in extract_skills("Backend Engineer", "We write golang microservices.")


def test_skills_empty_and_title_only():
    assert extract_skills("Software Engineer", None) == []
    assert extract_skills("Python Developer", None) == ["python"]
    assert extract_skills(None, None) == []


# --------------------------------------------------------------------------- #
# posted age / freshness
# --------------------------------------------------------------------------- #
def test_posted_age_days_and_is_fresh():
    assert posted_age_days("2026-12-23T00:30:00Z", NOW) == 0
    assert posted_age_days("2026-12-20T10:00:00Z", NOW) == 2
    assert posted_age_days("2026-12-10T10:00:00Z", NOW) == 12
    assert posted_age_days(None, NOW) is None
    assert posted_age_days("not-a-date", NOW) is None
    # future timestamp (timezone quirk) clamps to 0
    assert posted_age_days("2026-12-24T00:00:00Z", NOW) == 0
    assert is_fresh(0) and is_fresh(7) and not is_fresh(8) and not is_fresh(None)


# --------------------------------------------------------------------------- #
# normalize integration: cheap pass + deepen == full pass
# --------------------------------------------------------------------------- #
GH_RAW = {
    "id": 101,
    "title": "Junior Software Engineer",
    "absolute_url": "https://boards.greenhouse.io/acme/jobs/101",
    "location": {"name": "Remote - US"},
    "company_name": "Acme",
    "first_published": "2026-12-20T10:00:00Z",
    "updated_at": "2026-12-20T10:00:00Z",
    "content": "&lt;p&gt;Junior role. 0-1 years of experience. We use Python and React. "
    "We are unable to sponsor visas.&lt;/p&gt;",
    "departments": [{"name": "Engineering"}],
}

ASHBY_RAW = {
    "id": "a-1",
    "title": "Senior Machine Learning Engineer",
    "department": "Engineering",
    "team": "ML",
    "employmentType": "FullTime",
    "location": "Berlin",
    "publishedAt": "2026-12-01T00:00:00Z",
    "isListed": True,
    "isRemote": False,
    "workplaceType": "OnSite",
    "jobUrl": "https://jobs.ashbyhq.com/beta/a-1",
    "descriptionPlain": "We are looking for 6+ years of experience with Python, PyTorch and AWS. "
    "Visa sponsorship available. Salary is $180,000 - $220,000 per year.",
    "compensation": {
        "compensationTierSummary": "$180K – $220K",
        "scrapeableCompensationSalarySummary": "$180K - $220K",
        "summaryComponents": [
            {"compensationType": "Salary", "interval": "1 YEAR", "currencyCode": "USD", "minValue": 180000, "maxValue": 220000}
        ],
    },
}


def test_normalize_sets_enrichment_fields():
    r = normalize_job("greenhouse", "acme", "Acme", GH_RAW, include_description=True, now=NOW)
    assert r["boardUrl"] == "https://boards.greenhouse.io/acme"
    assert r["roleCategory"] == "engineering"
    assert r["visaSponsorship"] == "no_sponsorship"
    assert "python" in r["skills"] and "react" in r["skills"]
    assert r["postedAgeDays"] == 2 and r["isFresh"] is True

    a = normalize_job("ashby", "beta", "Beta", ASHBY_RAW, include_description=False, now=NOW)
    assert a["boardUrl"] == "https://jobs.ashbyhq.com/beta"
    assert a["roleCategory"] == "data_ml"
    assert a["visaSponsorship"] == "sponsored"
    assert {"python", "pytorch", "aws"} <= set(a["skills"])
    assert a["postedAgeDays"] == 22 and a["isFresh"] is False


def test_cheap_normalize_then_deepen_matches_deep_normalize():
    # greenhouse, description included
    deep = normalize_job("greenhouse", "acme", "Acme", GH_RAW, include_description=True, now=NOW)
    cheap = normalize_job("greenhouse", "acme", "Acme", GH_RAW, include_description=True, now=NOW, deep=False)
    assert cheap["experienceLevel"] == "entry"  # from the title
    assert cheap["minYearsRequired"] is None  # years only in the description
    assert cheap["visaSponsorship"] == "unknown"
    assert cheap["skills"] == []  # title has no skill tag
    assert cheap["roleCategory"] == deep["roleCategory"]  # cheap fields are already final
    assert cheap["isFresh"] is True
    deepen_record(cheap, "greenhouse", GH_RAW, now=NOW)
    for key in (
        "experienceLevel", "minYearsRequired", "maxYearsRequired", "experienceSignals",
        "salaryMin", "salaryMax", "salaryCurrency", "salaryRaw", "salarySource",
        "skills", "visaSponsorship", "postedAgeDays", "isFresh",
    ):
        assert cheap[key] == deep[key], key

    # ashby, description not included (analysis text still comes from the listing)
    deep_a = normalize_job("ashby", "beta", "Beta", ASHBY_RAW, include_description=False, now=NOW)
    cheap_a = normalize_job("ashby", "beta", "Beta", ASHBY_RAW, include_description=False, now=NOW, deep=False)
    assert cheap_a["experienceLevel"] == "senior"  # title signal is cheap
    assert cheap_a["minYearsRequired"] is None  # "6+ years" is only in the description
    assert cheap_a["salarySource"] == "ashby_compensation"  # structured salary is cheap
    assert cheap_a["visaSponsorship"] == "unknown"
    assert cheap_a["skills"] == []  # no skill tag in the title
    deepen_record(cheap_a, "ashby", ASHBY_RAW, now=NOW)
    assert cheap_a["minYearsRequired"] == 6
    for key in (
        "experienceLevel", "minYearsRequired", "experienceSignals", "skills", "visaSponsorship",
        "salaryRaw", "salaryUsdMax",
    ):
        assert cheap_a[key] == deep_a[key], key


def test_deepen_record_partial_parts():
    cheap = normalize_job("ashby", "beta", "Beta", ASHBY_RAW, include_description=False, now=NOW, deep=False)
    deepen_record(cheap, "ashby", ASHBY_RAW, now=NOW, experience=False, salary=True, enrichment=False)
    assert cheap["salarySource"] == "ashby_compensation"
    assert cheap["minYearsRequired"] is None  # experience part skipped
    assert cheap["visaSponsorship"] == "unknown"
    deepen_record(cheap, "ashby", ASHBY_RAW, now=NOW, experience=True, salary=False, enrichment=True)
    assert cheap["minYearsRequired"] == 6 and cheap["experienceLevel"] == "senior"
    assert cheap["visaSponsorship"] == "sponsored"


def test_watch_fields_include_role_and_visa():
    assert "roleCategory" in config.WATCH_FIELDS
    assert "visaSponsorship" in config.WATCH_FIELDS
    # time-relative fields must NOT be watch fields (daily churn)
    assert "isFresh" not in config.WATCH_FIELDS
    assert "postedAgeDays" not in config.WATCH_FIELDS
