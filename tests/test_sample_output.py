import json
from pathlib import Path

from src import config

ROOT = Path(__file__).parent.parent


def _sample():
    return json.loads((ROOT / "sample_output.json").read_text(encoding="utf-8"))


def _report():
    return json.loads((ROOT / "validation_report.json").read_text(encoding="utf-8"))


def test_sample_output_is_a_list_of_rows():
    rows = _sample()
    assert isinstance(rows, list) and len(rows) >= 10
    types = {r["changeType"] for r in rows}
    assert {"SEARCH", "NEW", "UPDATED", "CLOSED"} <= types


def test_sample_rows_match_dataset_schema():
    schema = json.loads((ROOT / ".actor" / "dataset_schema.json").read_text(encoding="utf-8"))
    fields = set(schema["fields"]["properties"].keys())
    rows = _sample()
    for row in rows:
        assert {"recordId", "id", "ats", "boardToken", "company", "title", "url", "location"} <= set(row)
        assert row["ats"] in config.SUPPORTED_ATS
        assert row["recordId"].startswith(f"{row['ats']}:{row['boardToken']}:")
        assert row["experienceLevel"] in config.EXPERIENCE_LEVELS
        assert row["changeType"] in config.CHANGE_TYPES
        assert isinstance(row["rawMetadata"], dict)
        unknown = set(row) - fields
        assert not unknown, f"fields not in dataset schema: {unknown}"
        if row["changeType"] == "UPDATED":
            assert row["changedFields"]
        if row["changeType"] == "CLOSED":
            assert row["closedAt"] and row["isActive"] is False
        if row["changeType"] in ("SEARCH", "NEW"):
            assert row.get("closedAt") is None


def test_validation_report_all_passed():
    report = _report()
    assert report["allPassed"] is True
    ids = [s["id"] for s in report["scenarios"]]
    assert ids == [
        "01_keyword_search",
        "02_entry_level_0_1yr",
        "03_salary_disclosed_only",
        "04_new_and_closed_watch",
        "05_preset_entry_level_remote",
        "06_preset_ai_startup_jobs",
        "07_preset_salary_disclosed_100k",
        "08_preset_hiring_signals_new_7d",
        "09_role_skills_visa_fields",
    ]
    for scenario in report["scenarios"]:
        assert scenario["passed"] is True, scenario["id"]
    assert report["actor"] == config.ACTOR_NAME
    assert report["actorVersion"] == config.ACTOR_VERSION


def test_validation_report_v11_enrichment_fields_present():
    report = _report()
    cov = report["enrichmentCoverage"]
    assert cov["rows"] >= 20
    assert cov["rowsWithBoardUrl"] == cov["rows"]
    assert set(cov["visaSponsorship"]) <= set(config.VISA_STATUSES)
    assert set(cov["roleCategory"]) <= set(config.ROLE_CATEGORIES)
    assert cov["rowsWithSkills"] > 0
    presets = {s["input"].get("preset") for s in report["scenarios"] if isinstance(s.get("input"), dict)}
    assert {"entry_level_remote", "ai_startup_jobs", "salary_disclosed_100k", "hiring_signals_new_7d"} <= presets


def test_sample_rows_have_v11_enrichment_fields():
    rows = _sample()
    for row in rows:
        assert "roleCategory" in row and row["roleCategory"] in config.ROLE_CATEGORIES
        assert "visaSponsorship" in row and row["visaSponsorship"] in config.VISA_STATUSES
        assert isinstance(row.get("skills"), list)
        assert "boardUrl" in row
        assert "postedAgeDays" in row and "isFresh" in row


def test_validation_report_watch_round2_has_all_change_types():
    report = _report()
    watch = [s for s in report["scenarios"] if s["id"] == "04_new_and_closed_watch"][0]
    assert watch["round1"]["types"] == ["NEW"]
    assert set(watch["round2"]["types"]) == {"CLOSED", "NEW", "UPDATED"}
    assert watch["round2"]["summary"]["counts"]["closed"] >= 1
    assert watch["round2"]["summary"]["counts"]["updated"] >= 1
    assert watch["round2"]["summary"]["counts"]["new"] >= 1
    assert watch["round2"]["summary"]["chargeEvents"].get("job-closed", 0) >= 1
    assert watch["round2"]["summary"]["chargeEvents"].get("job-changed", 0) >= 1


def test_validation_report_boards_db_metadata_present():
    report = _report()
    db = report["boardsDb"]
    assert db["count"] >= 600
    assert db["totalJobs"] >= 10_000
    assert set(db["byAts"]) == {"greenhouse", "lever", "ashby"}
