import pytest

from src.experience import extract_experience


def _ex(title, desc=""):
    return extract_experience(title, desc)


# --------------------------------------------------------------------------- #
# Title signals
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "title, expected",
    [
        ("Software Engineer Intern", "intern"),
        ("Engineering Internship — Summer 2027", "intern"),
        ("Chief Technology Officer", "executive"),
        ("VP of Engineering", "executive"),
        ("Director of Product", "executive"),
        ("Staff Software Engineer", "lead"),
        ("Principal Engineer", "lead"),
        ("Engineering Manager", "lead"),
        ("Tech Lead, Payments", "lead"),
        ("Senior Software Engineer", "senior"),
        ("Sr. Data Engineer", "senior"),
        ("Junior Data Analyst", "entry"),
        ("Entry Level Software Developer", "entry"),
        ("New Grad Software Engineer", "entry"),
        ("Software Engineer", "unspecified"),
    ],
)
def test_title_levels(title, expected):
    assert _ex(title)["experienceLevel"] == expected


# --------------------------------------------------------------------------- #
# Explicit year requirements
# --------------------------------------------------------------------------- #
def test_range_years():
    r = _ex("Software Engineer", "3-5 years of software engineering experience required.")
    assert (r["minYearsRequired"], r["maxYearsRequired"]) == (3, 5)
    assert r["experienceLevel"] == "mid"


def test_zero_to_one_years_is_entry():
    r = _ex("Software Engineer", "0-1 years of experience required. New grad welcome.")
    assert (r["minYearsRequired"], r["maxYearsRequired"]) == (0, 1)
    assert r["experienceLevel"] == "entry"


def test_zero_to_two_years_is_entry():
    r = _ex("Analyst", "0–2 years experience in a related field.")
    assert (r["minYearsRequired"], r["maxYearsRequired"]) == (0, 2)
    assert r["experienceLevel"] == "entry"


def test_plus_years():
    r = _ex("Solutions Engineer", "3+ years of customer relationship or account management experience.")
    assert r["minYearsRequired"] == 3
    assert r["maxYearsRequired"] is None
    assert r["experienceLevel"] == "mid"


def test_five_plus_years_is_senior():
    r = _ex("Backend Developer", "You bring 5+ years of experience building distributed systems.")
    assert r["minYearsRequired"] == 5
    assert r["experienceLevel"] == "senior"


def test_eight_plus_years_is_lead():
    r = _ex("Systems Engineer", "Minimum 8 years of experience in platform engineering.")
    assert r["minYearsRequired"] == 8
    assert r["experienceLevel"] == "lead"


def test_minimum_and_at_least():
    assert _ex("Product Manager", "At least 5 years of product management experience.")["minYearsRequired"] == 5
    assert _ex("Analyst", "Minimum 2 years of experience with SQL.")["minYearsRequired"] == 2


def test_experience_colon_years():
    r = _ex("Engineer", "Experience: 6 years in a similar role")
    assert r["minYearsRequired"] == 6
    assert r["experienceLevel"] == "senior"


def test_years_in_title_have_priority():
    r = _ex("Software Engineer (3-5 years)", "You will love our culture.")
    assert (r["minYearsRequired"], r["maxYearsRequired"]) == (3, 5)


# --------------------------------------------------------------------------- #
# No-experience / entry wording
# --------------------------------------------------------------------------- #
def test_no_experience_required_is_entry():
    r = _ex("Backend Engineer", "No experience required. Entry level candidates welcome.")
    assert r["experienceLevel"] == "entry"
    assert r["minYearsRequired"] is None


def test_new_grad_in_description_is_entry():
    r = _ex("Software Engineer", "We hire new grad engineers every year.")
    assert r["experienceLevel"] == "entry"


def test_not_entry_level_is_not_entry():
    r = _ex("Software Engineer", "Please note this is not an entry-level position.")
    assert r["experienceLevel"] == "unspecified"


# --------------------------------------------------------------------------- #
# False-positive guards (company history, perks, unrelated numbers)
# --------------------------------------------------------------------------- #
def test_company_history_years_are_ignored():
    r = _ex(
        "Software Engineer",
        "We've been in business for 25 years. Founded in 1998, our team has over 30 years of experience "
        "serving clients over the past 10 years.",
    )
    assert r["minYearsRequired"] is None and r["maxYearsRequired"] is None
    assert r["experienceLevel"] == "unspecified"


def test_lone_years_without_experience_context_ignored():
    r = _ex("Designer", "Annual leave: 25 days. Parental leave up to 2 years. 401k match after 1 year.")
    assert r["minYearsRequired"] is None and r["maxYearsRequired"] is None


def test_implausible_years_ignored():
    r = _ex("Engineer", "95 years of experience in the industry is not required.")
    # 95 > 30 → rejected as implausible
    assert r["minYearsRequired"] is None


def test_empty_inputs():
    r = _ex(None, None)
    assert r["experienceLevel"] == "unspecified"
    assert r["minYearsRequired"] is None and r["maxYearsRequired"] is None


def test_word_numbers_supported():
    r = _ex("Engineer", "You have three to five years of relevant experience.")
    assert (r["minYearsRequired"], r["maxYearsRequired"]) == (3, 5)
