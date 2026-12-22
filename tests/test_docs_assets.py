import json
import re
from pathlib import Path

import pytest

from src.pipeline import resolve_input

ROOT = Path(__file__).parent.parent


# --------------------------------------------------------------------------- #
# Docs
# --------------------------------------------------------------------------- #
def test_readme_has_required_sections():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "## MCP usage" in readme
    assert "greenhouse" in readme.lower() and "lever" in readme.lower() and "ashby" in readme.lower()
    assert "firstSeen" in readme and "closedAt" in readme and "changedFields" in readme
    assert "experienceLevel" in readme and "maxYearsRequired" in readme
    assert "$3" in readme and "$1" in readme  # pricing
    assert "example" in readme.lower()
    # v1.1.0: customer-first opening + presets + new fields
    for needle in ("preset", "entry_level_remote", "ai_startup_jobs", "hiring_signals_new_7d",
                   "salary_disclosed_100k", "board_watch_new_closed",
                   "visaSponsorship", "roleCategory", "skills", "boardUrl", "postedAgeDays", "isFresh"):
        assert needle in readme, needle


def test_changelog_has_v1():
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    assert "1.0.0" in changelog
    assert "1.1.0" in changelog


def test_listing_guide_and_prelaunch_checklist_exist():
    listing = (ROOT / "docs" / "LISTING_GUIDE.md").read_text(encoding="utf-8")
    checklist = (ROOT / "docs" / "PRELAUNCH_CHECKLIST.md").read_text(encoding="utf-8")
    assert "ats-jobs-feed" in listing.lower()
    for needle in ("307", "100", "free-plan", "publish", "Greenhouse", "Lever", "Ashby", "2026-12-23"):
        assert needle in checklist, needle


def test_docker_and_requirements():
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "apify/actor-python" in dockerfile
    assert "src.main" in dockerfile
    requirements = (ROOT / "requirements.txt").read_text(encoding="utf-8")
    assert "apify" in requirements and "httpx" in requirements
    assert (ROOT / ".dockerignore").exists()
    assert (ROOT / ".gitignore").exists()


# --------------------------------------------------------------------------- #
# Examples
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "filename",
    [
        "01_remote_engineering.json",
        "02_entry_level_0_1yr.json",
        "03_new_and_closed_watch.json",
        "04_salary_disclosed_only.json",
        "05_preset_entry_level_remote.json",
        "06_preset_ai_startup_jobs.json",
        "07_preset_hiring_signals_new_7d.json",
        "08_visa_friendly_roles.json",
    ],
)
def test_examples_exist_and_resolve(filename):
    path = ROOT / "examples" / filename
    assert path.exists(), filename
    data = json.loads(path.read_text(encoding="utf-8"))
    resolved = resolve_input(data)
    assert set(resolved) == set(resolve_input({}))


def test_preset_examples_use_their_preset():
    for filename, preset in (
        ("05_preset_entry_level_remote.json", "entry_level_remote"),
        ("06_preset_ai_startup_jobs.json", "ai_startup_jobs"),
        ("07_preset_hiring_signals_new_7d.json", "hiring_signals_new_7d"),
    ):
        resolved = resolve_input(json.loads((ROOT / "examples" / filename).read_text()))
        assert resolved["preset"] == preset
    visa = resolve_input(json.loads((ROOT / "examples" / "08_visa_friendly_roles.json").read_text()))
    assert visa["visaFriendlyOnly"] is True and visa["roleCategories"] == ["engineering", "data_ml"]
    assert visa["salaryOnly"] is True


def test_examples_express_their_scenario():
    ex1 = resolve_input(json.loads((ROOT / "examples" / "01_remote_engineering.json").read_text()))
    assert ex1["remoteOnly"] is True and ex1["keywords"]
    ex2 = resolve_input(json.loads((ROOT / "examples" / "02_entry_level_0_1yr.json").read_text()))
    assert ex2["maxYearsRequired"] <= 1 and "entry" in ex2["experienceLevels"]
    ex3 = resolve_input(json.loads((ROOT / "examples" / "03_new_and_closed_watch.json").read_text()))
    assert ex3["mode"] == "watch" and ex3["firstRunMode"] == "baseline"
    ex4 = resolve_input(json.loads((ROOT / "examples" / "04_salary_disclosed_only.json").read_text()))
    assert ex4["salaryOnly"] is True and ex4["minSalaryUsd"] > 0


# --------------------------------------------------------------------------- #
# Built-in board database
# --------------------------------------------------------------------------- #
def test_boards_db_shape_and_size():
    db = json.loads((ROOT / "data" / "boards.json").read_text(encoding="utf-8"))
    boards = db["boards"]
    assert isinstance(boards, list)
    assert db["count"] == len(boards)
    assert len(boards) >= 600, f"only {len(boards)} verified boards"
    assert db["totalJobs"] == sum(b["jobCount"] for b in boards)
    assert db["totalJobs"] >= 10_000
    by_ats = db["byAts"]
    assert set(by_ats) == {"greenhouse", "lever", "ashby"}
    assert by_ats["greenhouse"] > 0 and by_ats["ashby"] > 0 and by_ats["lever"] > 0
    seen = set()
    for b in boards:
        assert set(b) == {"ats", "token", "company", "industry", "jobCount", "lastVerified"}, b
        assert b["ats"] in ("greenhouse", "lever", "ashby")
        assert isinstance(b["jobCount"], int) and b["jobCount"] > 0
        assert b["lastVerified"] == "2026-12-23"
        key = (b["ats"], b["token"].lower())
        assert key not in seen, f"duplicate board {key}"
        seen.add(key)


def test_boards_db_contains_well_known_boards():
    db = json.loads((ROOT / "data" / "boards.json").read_text(encoding="utf-8"))
    keys = {(b["ats"], b["token"].lower()) for b in db["boards"]}
    for expected in [("greenhouse", "stripe"), ("greenhouse", "anthropic"), ("ashby", "openai"), ("ashby", "snowflake")]:
        assert expected in keys, expected


def test_board_candidates_file_shape():
    candidates = json.loads((ROOT / "data" / "board_candidates.json").read_text(encoding="utf-8"))
    assert isinstance(candidates, list) and len(candidates) > 600
    for c in candidates[:50]:
        assert c["ats"] in ("greenhouse", "lever", "ashby")
        assert c["token"]


# --------------------------------------------------------------------------- #
# No internal notes / personal data leaks in shippable files
# --------------------------------------------------------------------------- #
FORBIDDEN_TEXT = [
    "reports/",
    "deliverables/",
    "/workspace",
    "/Users/",
    "/home/",
    "킬 스위치",
    "기대매출",
]
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
PHONE_RE = re.compile(r"\b01[016789][-.\s]?\d{3,4}[-.\s]?\d{4}\b")
ALLOWED_EMAIL_DOMAINS = ("example.com", "example.org")


def test_no_internal_leaks_in_shippable_files():
    """No internal paths, personal data, e-mail addresses or phone numbers in shippable files."""
    skip_dirs = {".pytest_cache", "__pycache__", ".local_storage", ".git"}
    checked = 0
    for path in ROOT.rglob("*"):
        if not path.is_file() or path.suffix in {".png", ".pyc", ".zip"}:
            continue
        if any(part in skip_dirs for part in path.parts):
            continue
        if path.resolve() == Path(__file__).resolve():
            continue
        if path.name in {".boards_verify_cache.json"}:
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        rel = path.relative_to(ROOT)
        for needle in FORBIDDEN_TEXT:
            assert needle not in text, f"{needle!r} found in {rel}"
        for match in EMAIL_RE.finditer(text):
            assert match.group(0).lower().endswith(ALLOWED_EMAIL_DOMAINS), f"e-mail-like {match.group(0)!r} in {rel}"
        assert not PHONE_RE.search(text), f"phone-like number found in {rel}"
        checked += 1
    assert checked > 10
