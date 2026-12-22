from src.compensation import (
    extract_compensation,
    from_ashby,
    from_greenhouse,
    from_lever,
    parse_salary_text,
)


# --------------------------------------------------------------------------- #
# Ashby structured compensation
# --------------------------------------------------------------------------- #
def test_ashby_summary_components():
    comp = {
        "compensationTierSummary": "€150K – €250K • Offers Equity",
        "scrapeableCompensationSalarySummary": "€150K - €250K",
        "summaryComponents": [
            {"compensationType": "Salary", "interval": "1 YEAR", "currencyCode": "EUR", "minValue": 150000, "maxValue": 250000},
            {"compensationType": "EquityPercentage", "interval": "NONE", "currencyCode": None, "minValue": None, "maxValue": None},
        ],
    }
    r = from_ashby(comp)
    assert r["salaryMin"] == 150000 and r["salaryMax"] == 250000
    assert r["salaryCurrency"] == "EUR"
    assert r["salaryPeriod"] == "year"
    assert r["salaryRaw"] == "€150K - €250K"
    assert r["salaryUsdMax"] == int(round(250000 * 1.08))
    assert r["salarySource"] == "ashby_compensation"


def test_ashby_tiers_fallback():
    comp = {
        "compensationTiers": [
            {
                "tierSummary": "US Hourly",
                "components": [
                    {"compensationType": "Salary", "interval": "1 HOUR", "currencyCode": "USD", "minValue": 45, "maxValue": 60}
                ],
            }
        ]
    }
    r = from_ashby(comp)
    assert (r["salaryMin"], r["salaryMax"]) == (45, 60)
    assert r["salaryPeriod"] == "hour"
    assert r["salaryUsdMax"] == 60 * 2080


def test_ashby_text_summary_fallback():
    comp = {"scrapeableCompensationSalarySummary": "$140K - $180K"}
    r = from_ashby(comp)
    assert (r["salaryMin"], r["salaryMax"]) == (140000, 180000)
    assert r["salarySource"] == "ashby_summary_text"


def test_ashby_without_compensation():
    assert from_ashby(None) is None
    assert from_ashby({}) is None


# --------------------------------------------------------------------------- #
# Lever
# --------------------------------------------------------------------------- #
def test_lever_salary_range():
    r = from_lever({"min": 85000, "max": 175000, "currency": "USD", "interval": "per-year-salary"})
    assert (r["salaryMin"], r["salaryMax"]) == (85000, 175000)
    assert r["salaryCurrency"] == "USD" and r["salaryPeriod"] == "year"
    assert r["salarySource"] == "lever_salary_range"


def test_lever_hourly():
    r = from_lever({"min": 20, "max": 30, "currency": "USD", "interval": "per-hour-wage"})
    assert r["salaryPeriod"] == "hour"
    assert r["salaryUsdMax"] == 30 * 2080


def test_lever_none():
    assert from_lever(None) is None
    assert from_lever({}) is None


# --------------------------------------------------------------------------- #
# Greenhouse pay_input_ranges
# --------------------------------------------------------------------------- #
def test_greenhouse_annual_range():
    r = from_greenhouse([{"min_cents": 14570000, "max_cents": 20030000, "currency_type": "USD", "title": "Zone 1 Pay Range"}])
    assert (r["salaryMin"], r["salaryMax"]) == (145700, 200300)
    assert r["salaryPeriod"] == "year"
    assert r["salaryRaw"].startswith("Zone 1 Pay Range · USD 145,700 - 200,300")


def test_greenhouse_hourly_range_inferred():
    r = from_greenhouse([{"min_cents": 2400, "max_cents": 4000, "currency_type": "USD", "title": "US Hourly Range"}])
    assert (r["salaryMin"], r["salaryMax"]) == (24, 40)
    assert r["salaryPeriod"] == "hour"
    assert r["salaryUsdMin"] == 24 * 2080


def test_greenhouse_empty():
    assert from_greenhouse(None) is None
    assert from_greenhouse([]) is None


# --------------------------------------------------------------------------- #
# Text parsing
# --------------------------------------------------------------------------- #
def test_text_usd_range_with_period():
    r = parse_salary_text("The base salary range for this role is $120,000 - $160,000 per year.")
    assert (r["salaryMin"], r["salaryMax"]) == (120000, 160000)
    assert r["salaryCurrency"] == "USD" and r["salaryPeriod"] == "year"


def test_text_short_k_notation():
    r = parse_salary_text("Salary: $120K–$160K · Offers equity")
    assert (r["salaryMin"], r["salaryMax"]) == (120000, 160000)


def test_text_gbp():
    r = parse_salary_text("£90,000 to £110,000 annually")
    assert r["salaryCurrency"] == "GBP" and r["salaryMin"] == 90000
    assert r["salaryUsdMin"] == int(round(90000 * 1.27))


def test_text_hourly():
    r = parse_salary_text("Pay range: $50 - $65 per hour")
    assert r["salaryPeriod"] == "hour" and (r["salaryMin"], r["salaryMax"]) == (50, 65)
    assert r["salaryUsdMax"] == 65 * 2080


def test_text_cad_detected():
    r = parse_salary_text("Pay range: CAD 110,000 - 130,000")
    assert r["salaryCurrency"] == "CAD" and r["salaryPeriod"] == "year"


def test_text_european_thousands():
    r = parse_salary_text("€80.000 - €100.000 per year")
    assert (r["salaryMin"], r["salaryMax"]) == (80000, 100000)
    assert r["salaryCurrency"] == "EUR"


def test_text_suffix_currency():
    r = parse_salary_text("Compensation: 150000-220000 USD")
    assert r["salaryCurrency"] == "USD" and r["salaryMax"] == 220000


def test_text_perk_amount_ignored():
    assert parse_salary_text("We offer a competitive salary and $5 lunch stipend.") is None


def test_text_random_number_ignored():
    assert parse_salary_text("We were ranked #1 in 2024 and serve 5000 customers.") is None


# --------------------------------------------------------------------------- #
# Unified entry point
# --------------------------------------------------------------------------- #
def test_extract_compensation_lever_falls_back_to_text():
    raw = {"salaryRange": None}
    r = extract_compensation("lever", raw, "Salary: $100,000 - $130,000 per year")
    assert r["salarySource"] == "description_text"
    assert (r["salaryMin"], r["salaryMax"]) == (100000, 130000)


def test_extract_compensation_none():
    r = extract_compensation("greenhouse", {}, "No salary information here.")
    assert r["salarySource"] == "none" and r["salaryMin"] is None
