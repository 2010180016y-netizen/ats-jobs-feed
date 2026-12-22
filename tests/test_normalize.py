from src.normalize import derive_workplace, normalize_job, strip_html


# --------------------------------------------------------------------------- #
# HTML cleaning
# --------------------------------------------------------------------------- #
def test_strip_html_entity_encoded_greenhouse_content():
    raw = "&lt;p&gt;We need &lt;strong&gt;5+ years&lt;/strong&gt; of experience.&lt;/p&gt;&lt;p&gt;Join us!&lt;/p&gt;"
    text = strip_html(raw)
    assert "We need 5+ years of experience." in text
    assert "Join us!" in text
    assert "<" not in text and "&lt;" not in text


def test_strip_html_lists_become_bullets():
    text = strip_html("<ul><li>Python</li><li>SQL</li></ul>")
    assert "- Python" in text and "- SQL" in text


def test_strip_html_removes_scripts_and_styles():
    text = strip_html("<style>.x{color:red}</style><script>alert(1)</script><p>Hello</p>")
    assert text == "Hello"


def test_strip_html_empty():
    assert strip_html(None) == ""
    assert strip_html("") == ""


# --------------------------------------------------------------------------- #
# Workplace derivation
# --------------------------------------------------------------------------- #
def test_derive_workplace_remote_location():
    assert derive_workplace("Remote - US") == (True, "remote")
    assert derive_workplace("San Francisco, CA") == (False, "on-site")
    assert derive_workplace("Hybrid - London") == (False, "hybrid")
    assert derive_workplace(None) == (False, "unknown")


def test_derive_workplace_explicit_wins():
    assert derive_workplace("Berlin", "remote") == (True, "remote")
    assert derive_workplace("Remote", "onsite", False) == (False, "on-site")
    assert derive_workplace("Anywhere", None, True) == (True, "remote")


# --------------------------------------------------------------------------- #
# Greenhouse
# --------------------------------------------------------------------------- #
GH_RAW = {
    "id": 8138044,
    "title": "Senior Software Engineer",
    "absolute_url": "https://stripe.com/jobs/search?gh_jid=8138044",
    "location": {"name": "Remote - US"},
    "company_name": "Stripe",
    "first_published": "2026-09-18T13:27:51-04:00",
    "updated_at": "2026-12-15T17:31:45-05:00",
    "content": "&lt;p&gt;We need 5+ years of experience.&lt;/p&gt;",
    "departments": [{"id": 1, "name": "Engineering"}],
    "offices": [{"id": 2, "name": "US Remote"}],
    "metadata": [{"name": "Employment Type", "value": "Full-time"}],
    "pay_input_ranges": [
        {"min_cents": 14570000, "max_cents": 20030000, "currency_type": "USD", "title": "Zone 1 Pay Range"}
    ],
}


def test_normalize_greenhouse():
    r = normalize_job("greenhouse", "stripe", "Stripe", GH_RAW, include_description=True, scraped_at="2026-12-23T00:00:00Z")
    assert r["recordId"] == "greenhouse:stripe:8138044"
    assert r["ats"] == "greenhouse" and r["boardToken"] == "stripe" and r["company"] == "Stripe"
    assert r["title"] == "Senior Software Engineer"
    assert r["url"] == "https://stripe.com/jobs/search?gh_jid=8138044"
    assert r["location"] == "Remote - US" and r["isRemote"] is True and r["workplaceType"] == "remote"
    assert r["department"] == "Engineering"
    assert r["employmentType"] == "Full-time"
    assert r["postedAt"] == "2026-09-18T17:27:51Z"
    assert r["updatedAt"] == "2026-12-15T22:31:45Z"
    assert r["descriptionText"] == "We need 5+ years of experience."
    assert r["experienceLevel"] == "senior" and r["minYearsRequired"] == 5
    assert r["salaryMin"] == 145700 and r["salaryMax"] == 200300 and r["salaryCurrency"] == "USD"
    assert r["salaryPeriod"] == "year" and r["salarySource"] == "greenhouse_pay_range"
    assert r["dataSource"] == "greenhouse_public_api"
    assert r["rawMetadata"]["requisitionId"] is None
    assert r["rawMetadata"]["officeNames"] == "US Remote"


def test_normalize_greenhouse_without_description_uses_title_only():
    raw = dict(GH_RAW)
    raw.pop("content")
    r = normalize_job("greenhouse", "stripe", "Stripe", raw, include_description=False)
    assert r["descriptionText"] is None
    assert r["experienceLevel"] == "senior"  # from the title
    assert r["minYearsRequired"] is None  # years were only in the description
    assert r["salaryMin"] == 145700  # pay_input_ranges still present with pay_transparency=true


# --------------------------------------------------------------------------- #
# Lever
# --------------------------------------------------------------------------- #
LEVER_RAW = {
    "id": "ad208490-4052-4f91-a57e-433f2d1e484b",
    "text": "Customer Success Analyst",
    "hostedUrl": "https://jobs.lever.co/leverdemo/ad208490",
    "applyUrl": "https://jobs.lever.co/leverdemo/ad208490/apply",
    "categories": {
        "commitment": "Regular Full Time (Salary)",
        "department": "Customer Success",
        "location": "Atlanta, Georgia",
        "team": "Customer Success Team",
        "allLocations": ["Atlanta, Georgia"],
    },
    "createdAt": 1788199939703,
    "workplaceType": "hybrid",
    "country": "US",
    "descriptionPlain": "Join a scaling, tight-knit team. 3+ years of experience required.",
    "lists": [{"text": "Skill Set:", "content": "<li>3+ years of customer relationship experience</li>"}],
    "additionalPlain": "Benefits: medical, dental.",
    "salaryRange": {"min": 85000, "max": 175000, "currency": "USD", "interval": "per-year-salary"},
}


def test_normalize_lever():
    r = normalize_job("lever", "leverdemo", "Lever Demo", LEVER_RAW, include_description=True)
    assert r["recordId"] == "lever:leverdemo:ad208490-4052-4f91-a57e-433f2d1e484b"
    assert r["ats"] == "lever" and r["company"] == "Lever Demo"
    assert r["title"] == "Customer Success Analyst"
    assert r["url"] == "https://jobs.lever.co/leverdemo/ad208490"
    assert r["location"] == "Atlanta, Georgia"
    assert r["isRemote"] is False and r["workplaceType"] == "hybrid"
    assert r["department"] == "Customer Success" and r["team"] == "Customer Success Team"
    assert r["employmentType"] == "Regular Full Time (Salary)"
    assert r["postedAt"] is not None and r["postedAt"].endswith("Z")
    assert "3+ years of customer relationship experience" in r["descriptionText"]
    assert "Benefits: medical, dental." in r["descriptionText"]
    assert r["experienceLevel"] == "mid" and r["minYearsRequired"] == 3
    assert (r["salaryMin"], r["salaryMax"]) == (85000, 175000)
    assert r["salarySource"] == "lever_salary_range"
    assert r["rawMetadata"]["workplaceType"] == "hybrid"


def test_normalize_lever_without_description_still_analyses_text():
    r = normalize_job("lever", "leverdemo", "Lever Demo", LEVER_RAW, include_description=False)
    assert r["descriptionText"] is None
    # analysis still sees the Lever description that arrives with the listing
    assert r["minYearsRequired"] == 3
    assert r["experienceLevel"] == "mid"


# --------------------------------------------------------------------------- #
# Ashby
# --------------------------------------------------------------------------- #
ASHBY_RAW = {
    "id": "7458d4e9-da2e-47bd-98cb-acfda43d42b2",
    "title": "Engineering Leader - EU",
    "department": "Engineering",
    "team": "EMEA Engineering",
    "employmentType": "FullTime",
    "location": "Remote - European Union",
    "secondaryLocations": [{"location": "Spain"}, {"location": "Italy"}],
    "publishedAt": "2026-11-30T09:00:00.000Z",
    "isListed": True,
    "isRemote": True,
    "workplaceType": "Remote",
    "jobUrl": "https://jobs.ashbyhq.com/ashby/7458d4e9",
    "applyUrl": "https://jobs.ashbyhq.com/ashby/7458d4e9/apply",
    "descriptionPlain": "We are looking for 8+ years of engineering experience. Entry level candidates welcome too?",
    "descriptionHtml": "<p>ignored when plain is present</p>",
    "compensation": {
        "compensationTierSummary": "€150K – €250K • Offers Equity",
        "scrapeableCompensationSalarySummary": "€150K - €250K",
        "summaryComponents": [
            {"compensationType": "Salary", "interval": "1 YEAR", "currencyCode": "EUR", "minValue": 150000, "maxValue": 250000}
        ],
    },
}


def test_normalize_ashby():
    r = normalize_job("ashby", "ashby", "Ashby", ASHBY_RAW, include_description=True)
    assert r["recordId"] == "ashby:ashby:7458d4e9-da2e-47bd-98cb-acfda43d42b2"
    assert r["title"] == "Engineering Leader - EU"
    assert r["url"] == "https://jobs.ashbyhq.com/ashby/7458d4e9"
    assert r["location"] == "Remote - European Union"
    assert r["isRemote"] is True and r["workplaceType"] == "remote"
    assert r["department"] == "Engineering" and r["team"] == "EMEA Engineering"
    assert r["employmentType"] == "Full-time"
    assert r["postedAt"] == "2026-11-30T09:00:00Z"
    assert r["descriptionText"].startswith("We are looking for 8+ years")
    assert r["minYearsRequired"] == 8 and r["experienceLevel"] == "lead"
    assert (r["salaryMin"], r["salaryMax"]) == (150000, 250000)
    assert r["salaryCurrency"] == "EUR" and r["salaryPeriod"] == "year"
    assert r["salarySource"] == "ashby_compensation"
    assert r["rawMetadata"]["secondaryLocations"] == ["Spain", "Italy"]


def test_normalize_ashby_unlisted_job_is_dropped():
    raw = dict(ASHBY_RAW, isListed=False)
    assert normalize_job("ashby", "ashby", "Ashby", raw) is None


def test_normalize_ashby_part_time_mapping():
    raw = dict(ASHBY_RAW, employmentType="PartTime")
    assert normalize_job("ashby", "ashby", "Ashby", raw)["employmentType"] == "Part-time"


def test_normalize_unknown_ats():
    assert normalize_job("workday", "acme", "Acme", {}) is None


# --------------------------------------------------------------------------- #
# Common fields
# --------------------------------------------------------------------------- #
def test_every_record_has_required_schema_fields():
    required = [
        "id", "ats", "boardToken", "company", "title", "url", "location", "isRemote", "workplaceType",
        "department", "team", "employmentType", "postedAt", "updatedAt", "descriptionText",
        "experienceLevel", "maxYearsRequired", "minYearsRequired", "salaryMin", "salaryMax",
        "salaryCurrency", "salaryPeriod", "salaryRaw", "rawMetadata", "recordId", "scrapedAt",
    ]
    for ats, raw in (("greenhouse", GH_RAW), ("lever", LEVER_RAW), ("ashby", ASHBY_RAW)):
        r = normalize_job(ats, "tok", "Co", raw, include_description=True)
        for field in required:
            assert field in r, f"{ats} missing {field}"
