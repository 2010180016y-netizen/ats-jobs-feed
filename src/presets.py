"""One-click presets: a customer picks one value and presses Run.

Each preset is a small set of input values that solves one concrete customer problem.
A value the customer typed themselves (anything that differs from the input schema
default) always wins over the preset — only untouched / default-valued fields are
filled in from the preset.
"""

from __future__ import annotations

from typing import Any

# The input-schema defaults. A raw input value equal to its default is treated as
# "untouched" so a preset can still fill the field (the Apify Console sends the
# default values when the user leaves a field alone).
SCHEMA_DEFAULTS: dict[str, Any] = {
    "mode": "search",
    "ats": ["greenhouse", "lever", "ashby"],
    "boards": [],
    "maxBoards": 100,
    "keywords": [],
    "excludeKeywords": [],
    "locations": [],
    "remoteOnly": False,
    "experienceLevels": [],
    "maxYearsRequired": None,
    "salaryOnly": False,
    "minSalaryUsd": None,
    "postedWithinDays": None,
    "firstRunMode": "emitAll",
    "snapshotKey": "ats-jobs-watch-state",
    "webhookUrl": "",
    "includeDescription": False,
    "maxResults": 100,
    "freeTierMaxResults": 20,
    "industries": [],
    "minJobCount": 0,
    "maxLeverBoards": 25,
    "boardSort": "largest",
    "boardSeed": 42,
    "roleCategories": [],
    "visaFriendlyOnly": False,
    "earlyStop": True,
}

PRESETS: dict[str, dict[str, Any]] = {
    # 1) New grad / junior job seekers who need a remote, 0-1 year role.
    "entry_level_remote": {
        "remoteOnly": True,
        "experienceLevels": ["entry", "intern"],
        "maxYearsRequired": 1,
        "postedWithinDays": 30,
        "boardSort": "balanced",
        "maxBoards": 40,
        "maxResults": 50,
    },
    # 2) Job seekers targeting AI / ML startups — AI/ML boards only, technical roles.
    # All AI/ML boards are small (~4k open jobs), so the preset scans the full set.
    "ai_startup_jobs": {
        "industries": ["AI / Machine Learning"],
        "roleCategories": ["engineering", "data_ml"],
        "postedWithinDays": 30,
        "maxBoards": 60,
        "maxResults": 50,
        "earlyStop": False,
    },
    # 3) B2B sales / recruiters: who is hiring right now (jobs posted in the last 7 days).
    "hiring_signals_new_7d": {
        "mode": "search",
        "postedWithinDays": 7,
        "boardSort": "balanced",
        "maxBoards": 100,
        "maxResults": 100,
    },
    # 4) Salary transparency seekers: only postings that publish $100k+ a year.
    "salary_disclosed_100k": {
        "salaryOnly": True,
        "minSalaryUsd": 100000,
        "postedWithinDays": 45,
        "maxBoards": 80,
        "maxResults": 50,
    },
    # 5) Board watchers: snapshot a board set, then get NEW / UPDATED / CLOSED deltas.
    # Greenhouse + Ashby (30 boards, balanced): the baseline finishes in seconds — Lever is
    # 1 request/s with long descriptions, so add it via `custom` when you need Lever too.
    "board_watch_new_closed": {
        "mode": "watch",
        "firstRunMode": "baseline",
        "ats": ["greenhouse", "ashby"],
        "boardSort": "balanced",
        "maxBoards": 20,
        "maxResults": 100,
        "snapshotKey": "ats-jobs-board-watch",
    },
}

PRESET_NAMES: tuple[str, ...] = ("custom", *PRESETS.keys())

PRESET_TITLES: dict[str, str] = {
    "custom": "custom — no preset; use the inputs below",
    "entry_level_remote": "entry_level_remote — remote entry-level / intern jobs (0-1 yrs, posted ≤30d)",
    "ai_startup_jobs": "ai_startup_jobs — engineering & data/ML roles at AI/ML companies (posted ≤30d)",
    "hiring_signals_new_7d": "hiring_signals_new_7d — fresh hiring signals: jobs posted in the last 7 days",
    "salary_disclosed_100k": "salary_disclosed_100k — salary-disclosed jobs paying $100k+/year",
    "board_watch_new_closed": "board_watch_new_closed — watch mode: NEW / UPDATED / CLOSED deltas",
}


def _is_explicit_override(raw: dict[str, Any], key: str) -> bool:
    """True when the customer set this field to something other than the schema default."""
    if key not in raw:
        return False
    value = raw[key]
    if value is None:
        return False
    if isinstance(value, str) and not value.strip():
        return False
    if isinstance(value, (list, tuple)) and len(value) == 0:
        return False
    default = SCHEMA_DEFAULTS.get(key)
    return value != default


def apply_preset(raw: dict[str, Any]) -> tuple[dict[str, Any], str, list[str], list[str]]:
    """Return ``(effective_raw, preset_name, applied_fields, overridden_fields)``.

    Raises ``KeyError`` for an unknown preset name (the caller turns it into InputError).
    """
    name = str(raw.get("preset") or "custom").strip()
    if name not in PRESET_NAMES:
        raise KeyError(name)
    preset = PRESETS.get(name) or {}
    effective = dict(raw)
    applied: list[str] = []
    overridden: list[str] = []
    for key, value in preset.items():
        if _is_explicit_override(raw, key):
            overridden.append(key)
            continue
        effective[key] = value
        applied.append(key)
    return effective, name, applied, overridden
