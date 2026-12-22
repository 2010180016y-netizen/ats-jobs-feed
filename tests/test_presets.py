import json
from pathlib import Path

import pytest

from src.pipeline import InputError, resolve_input
from src.presets import PRESETS, PRESET_NAMES, SCHEMA_DEFAULTS, apply_preset

ROOT = Path(__file__).parent.parent


def _input_schema():
    return json.loads((ROOT / ".actor" / "input_schema.json").read_text(encoding="utf-8"))


def test_preset_enum_matches_presets_module():
    schema = _input_schema()
    assert schema["properties"]["preset"]["enum"] == list(PRESET_NAMES)
    assert "custom" in PRESET_NAMES and len(PRESETS) == len(PRESET_NAMES) - 1


def test_preset_is_the_first_schema_property():
    props = list(_input_schema()["properties"].keys())
    assert props[0] == "preset"


def test_schema_defaults_match_presets_module():
    props = _input_schema()["properties"]
    for key, prop in props.items():
        if key == "preset":
            continue
        assert key in SCHEMA_DEFAULTS, key
        if "default" in prop:
            assert SCHEMA_DEFAULTS[key] == prop["default"], key


def test_custom_preset_changes_nothing():
    inp = resolve_input({})
    assert inp["preset"] == "custom"
    assert inp["maxBoards"] == 100 and inp["remoteOnly"] is False
    resolved = resolve_input({"preset": "custom", "keywords": ["react"]})
    assert resolved["keywords"] == ["react"] and resolved["experienceLevels"] == []


def test_unknown_preset_is_rejected():
    with pytest.raises(InputError):
        resolve_input({"preset": "unicorn_jobs"})


def test_entry_level_remote_preset():
    inp = resolve_input({"preset": "entry_level_remote"})
    assert inp["remoteOnly"] is True
    assert inp["experienceLevels"] == ["entry", "intern"]
    assert inp["maxYearsRequired"] == 1
    assert inp["postedWithinDays"] == 30
    assert inp["boardSort"] == "balanced"
    assert inp["maxBoards"] == 40 and inp["maxResults"] == 50


def test_ai_startup_jobs_preset():
    inp = resolve_input({"preset": "ai_startup_jobs"})
    assert inp["industries"] == ["AI / Machine Learning"]
    assert inp["roleCategories"] == ["engineering", "data_ml"]
    assert inp["postedWithinDays"] == 30
    assert inp["earlyStop"] is False  # scans the full (small) AI board set


def test_hiring_signals_new_7d_preset():
    inp = resolve_input({"preset": "hiring_signals_new_7d"})
    assert inp["mode"] == "search"
    assert inp["postedWithinDays"] == 7
    assert inp["maxResults"] == 100
    assert inp["boardSort"] == "balanced"


def test_salary_disclosed_100k_preset():
    inp = resolve_input({"preset": "salary_disclosed_100k"})
    assert inp["salaryOnly"] is True
    assert inp["minSalaryUsd"] == 100000
    assert inp["postedWithinDays"] == 45


def test_board_watch_new_closed_preset():
    inp = resolve_input({"preset": "board_watch_new_closed"})
    assert inp["mode"] == "watch"
    assert inp["firstRunMode"] == "baseline"
    assert inp["ats"] == ["greenhouse", "ashby"]
    assert inp["boardSort"] == "balanced" and inp["maxBoards"] == 20
    assert inp["snapshotKey"] == "ats-jobs-board-watch"
    assert inp["maxResults"] == 100


def test_explicit_non_default_value_overrides_preset():
    inp = resolve_input({"preset": "entry_level_remote", "maxResults": 20, "postedWithinDays": 14})
    assert inp["maxResults"] == 20 and inp["postedWithinDays"] == 14
    # untouched preset fields still apply
    assert inp["remoteOnly"] is True and inp["experienceLevels"] == ["entry", "intern"]


def test_schema_default_values_do_not_override_preset():
    # The Apify Console submits the schema defaults for untouched fields.
    raw = {"preset": "salary_disclosed_100k", "mode": "search", "maxBoards": 100, "salaryOnly": False, "postedWithinDays": None}
    inp = resolve_input(raw)
    assert inp["salaryOnly"] is True and inp["minSalaryUsd"] == 100000
    assert inp["postedWithinDays"] == 45 and inp["maxBoards"] == 80


def test_preset_with_filters_still_accepts_extra_filters():
    inp = resolve_input({"preset": "ai_startup_jobs", "keywords": ["llm"], "visaFriendlyOnly": True, "maxResults": 25})
    assert inp["keywords"] == ["llm"] and inp["visaFriendlyOnly"] is True
    assert inp["maxResults"] == 25 and inp["industries"] == ["AI / Machine Learning"]


def test_apply_preset_reports_applied_and_overridden_fields():
    effective, name, applied, overridden = apply_preset({"preset": "salary_disclosed_100k", "maxResults": 10})
    assert name == "salary_disclosed_100k"
    assert "minSalaryUsd" in applied and "maxResults" in overridden
    assert effective["maxResults"] == 10 and effective["minSalaryUsd"] == 100000


@pytest.mark.parametrize("name", [n for n in PRESET_NAMES if n != "custom"])
def test_every_preset_resolves_to_a_valid_input(name):
    inp = resolve_input({"preset": name})
    assert set(inp) == set(resolve_input({}))
    assert inp["preset"] == name
