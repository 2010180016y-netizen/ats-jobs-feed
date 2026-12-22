"""Orchestration: input validation → board selection → fetch → normalise →
filter → watch diff → emit rows → summary → optional webhook.

The Actor entry point (:mod:`src.main`) wraps this with the Apify SDK; tests
drive :class:`AtsJobsPipeline` directly with in-memory callbacks.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable

from . import config
from .billing import apply_plan_cap, count_charge_events
from .clients import AtsHttpClient, InvalidTokenError, fetch_boards, validate_token
from .normalize import deepen_record, normalize_job
from .notify import build_payload, post_webhook, redact_url, validate_webhook_url, WebhookUrlError
from .presets import PRESETS, PRESET_NAMES, apply_preset
from .watch import diff_and_update, filter_signature

_SNAPSHOT_KEY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")

# Filters that need the description-text analysis (deep pass). Without any of them the
# cheap pass decides every filter and search runs can stop fetching early.
_DEEP_FILTER_KEYS = ("experienceLevels", "maxYearsRequired", "salaryOnly", "minSalaryUsd", "visaFriendlyOnly")

_ATS_BALANCE_WEIGHTS = {"greenhouse": 12, "ashby": 5, "lever": 3}


def has_deep_filters(inp: dict[str, Any]) -> bool:
    """True when a filter depends on the description-text analysis."""
    for key in _DEEP_FILTER_KEYS:
        value = inp.get(key)
        if isinstance(value, bool):
            if value:
                return True
        elif value not in (None, "", []):
            return True
    return False


class InputError(ValueError):
    """Invalid Actor input (reported before any network call)."""


# --------------------------------------------------------------------------- #
# Input resolution
# --------------------------------------------------------------------------- #
def _as_bool(value: Any, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "y", "on")
    return bool(value)


def _as_int(value: Any, default: int | None = None, lo: int | None = None, hi: int | None = None, *, name: str = "value") -> int | None:
    if value is None or value == "":
        return default
    try:
        number = int(float(value))
    except (TypeError, ValueError) as exc:
        raise InputError(f"{name} must be an integer (got {value!r})") from exc
    if lo is not None:
        number = max(lo, number)
    if hi is not None:
        number = min(hi, number)
    return number


def _as_str_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        value = [value]
    out: list[str] = []
    if isinstance(value, (list, tuple)):
        for item in value:
            text = str(item).strip()
            if text and text not in out:
                out.append(text)
    return out


def _normalize_board_spec(spec: str) -> str:
    """Normalise one board reference: ``ats:token`` | ``ats/token`` | bare token."""
    text = str(spec).strip()
    if not text:
        raise InputError("boards: empty entry")
    ats: str | None = None
    token: str | None = None
    if ":" in text:
        ats, token = text.split(":", 1)
    elif "/" in text and text.split("/", 1)[0].strip().lower() in config.SUPPORTED_ATS:
        ats, token = text.split("/", 1)
    if ats is not None and token is not None:
        ats = ats.strip().lower()
        token = token.strip()
        if ats not in config.SUPPORTED_ATS:
            raise InputError(f"boards: unsupported ats {ats!r} (allowed: {', '.join(config.SUPPORTED_ATS)})")
        try:
            token = validate_token(token)
        except InvalidTokenError as exc:
            raise InputError(f"boards: {exc}") from exc
        return f"{ats}:{token}"
    try:
        return validate_token(text)
    except InvalidTokenError as exc:
        raise InputError(
            f"boards: {exc} — use the form 'ats:token' (e.g. 'greenhouse:stripe', 'ashby:openai', 'lever:spotify')"
        ) from exc


def resolve_input(raw_input: dict[str, Any] | None) -> dict[str, Any]:
    """Validate and normalise Actor input; return a dict matching the input schema.

    A ``preset`` fills its fields first; any value the customer set to something other
    than the schema default wins over the preset.
    """
    if raw_input is None:
        raw_input = {}
    if not isinstance(raw_input, dict):
        raise InputError("input must be a JSON object")
    preset_raw = str(raw_input.get("preset") or "custom").strip()
    if preset_raw not in PRESET_NAMES:
        raise InputError(f"preset must be one of {', '.join(PRESET_NAMES)} (got {preset_raw!r})")
    effective, preset_name, _applied, _overridden = apply_preset(dict(raw_input))
    raw = effective

    ats_raw = _as_str_list(raw.get("ats")) or list(config.SUPPORTED_ATS)
    ats: list[str] = []
    for value in ats_raw:
        name = value.lower()
        if name not in config.SUPPORTED_ATS:
            raise InputError(f"ats: unsupported value {value!r} (allowed: {', '.join(config.SUPPORTED_ATS)})")
        if name not in ats:
            ats.append(name)

    mode = str(raw.get("mode") or "search").strip().lower()
    if mode not in config.MODES:
        raise InputError(f"mode must be one of {', '.join(config.MODES)} (got {mode!r})")

    first_run_mode = str(raw.get("firstRunMode") or "emitAll").strip()
    if first_run_mode not in config.FIRST_RUN_MODES:
        raise InputError(f"firstRunMode must be one of {', '.join(config.FIRST_RUN_MODES)} (got {first_run_mode!r})")

    boards = [_normalize_board_spec(spec) for spec in _as_str_list(raw.get("boards"))]
    max_boards = _as_int(raw.get("maxBoards"), config.DEFAULT_MAX_BOARDS, 0, config.MAX_MAX_BOARDS, name="maxBoards")

    keywords = _as_str_list(raw.get("keywords"))
    exclude_keywords = _as_str_list(raw.get("excludeKeywords"))
    locations = _as_str_list(raw.get("locations"))
    remote_only = _as_bool(raw.get("remoteOnly"), False)

    experience_levels: list[str] = []
    for value in _as_str_list(raw.get("experienceLevels")):
        level = value.lower()
        if level not in config.EXPERIENCE_LEVELS:
            raise InputError(
                f"experienceLevels: unknown level {value!r} (allowed: {', '.join(config.EXPERIENCE_LEVELS)})"
            )
        if level not in experience_levels:
            experience_levels.append(level)

    max_years = _as_int(raw.get("maxYearsRequired"), None, 0, 30, name="maxYearsRequired")
    salary_only = _as_bool(raw.get("salaryOnly"), False)
    min_salary = _as_int(raw.get("minSalaryUsd"), None, 0, 5_000_000, name="minSalaryUsd")
    posted_days = _as_int(raw.get("postedWithinDays"), None, 1, 365, name="postedWithinDays")
    include_description = _as_bool(raw.get("includeDescription"), False)
    max_results = _as_int(raw.get("maxResults"), config.DEFAULT_MAX_RESULTS, 1, config.MAX_RESULTS_LIMIT, name="maxResults")
    free_tier_max = _as_int(
        raw.get("freeTierMaxResults"), config.FREE_TIER_DEFAULT_MAX_RESULTS, 1, config.MAX_FREE_TIER_CAP,
        name="freeTierMaxResults",
    )

    webhook_raw = str(raw.get("webhookUrl") or "").strip()
    if webhook_raw:
        try:
            webhook_url = validate_webhook_url(webhook_raw)
        except WebhookUrlError as exc:
            raise InputError(f"webhookUrl: {exc}") from exc
    else:
        webhook_url = ""

    snapshot_key = str(raw.get("snapshotKey") or config.DEFAULT_SNAPSHOT_KEY).strip()
    if not _SNAPSHOT_KEY_RE.match(snapshot_key):
        raise InputError("snapshotKey must be 1-100 chars of letters, digits, '.', '_' or '-'")

    # ---- v1.1.0 inputs ----------------------------------------------------
    industries = _as_str_list(raw.get("industries"))
    min_job_count = _as_int(raw.get("minJobCount"), config.DEFAULT_MIN_JOB_COUNT, 0, 1_000_000, name="minJobCount")
    max_lever = _as_int(
        raw.get("maxLeverBoards"), config.DEFAULT_MAX_LEVER_BOARDS, 0, config.MAX_MAX_LEVER_BOARDS,
        name="maxLeverBoards",
    )
    board_sort = str(raw.get("boardSort") or config.DEFAULT_BOARD_SORT).strip().lower()
    if board_sort not in config.BOARD_SORTS:
        raise InputError(f"boardSort must be one of {', '.join(config.BOARD_SORTS)} (got {board_sort!r})")
    board_seed = _as_int(raw.get("boardSeed"), config.DEFAULT_BOARD_SEED, -2_000_000_000, 2_000_000_000, name="boardSeed")
    role_categories: list[str] = []
    for value in _as_str_list(raw.get("roleCategories")):
        category = value.lower()
        if category not in config.ROLE_CATEGORIES:
            raise InputError(
                f"roleCategories: unknown category {value!r} (allowed: {', '.join(config.ROLE_CATEGORIES)})"
            )
        if category not in role_categories:
            role_categories.append(category)
    visa_friendly = _as_bool(raw.get("visaFriendlyOnly"), False)
    early_stop = _as_bool(raw.get("earlyStop"), True)

    return {
        "preset": preset_name,
        "ats": ats,
        "mode": mode,
        "firstRunMode": first_run_mode,
        "boards": boards,
        "maxBoards": max_boards,
        "industries": industries,
        "minJobCount": min_job_count,
        "maxLeverBoards": max_lever,
        "boardSort": board_sort,
        "boardSeed": board_seed,
        "keywords": keywords,
        "excludeKeywords": exclude_keywords,
        "locations": locations,
        "remoteOnly": remote_only,
        "experienceLevels": experience_levels,
        "maxYearsRequired": max_years,
        "salaryOnly": salary_only,
        "minSalaryUsd": min_salary,
        "postedWithinDays": posted_days,
        "visaFriendlyOnly": visa_friendly,
        "roleCategories": role_categories,
        "earlyStop": early_stop,
        "includeDescription": include_description,
        "maxResults": max_results,
        "freeTierMaxResults": free_tier_max,
        "webhookUrl": webhook_url,
        "snapshotKey": snapshot_key,
    }


# --------------------------------------------------------------------------- #
# Boards DB
# --------------------------------------------------------------------------- #
def load_boards_db(path: str | Path | None = None) -> dict[str, Any]:
    """Load the built-in verified board directory (``data/boards.json``)."""
    db_path = Path(path) if path else config.BOARDS_DB_PATH
    data = json.loads(db_path.read_text(encoding="utf-8"))
    if isinstance(data, list):
        return {"boards": data, "count": len(data)}
    if not isinstance(data, dict) or not isinstance(data.get("boards"), list):
        raise InputError("built-in board DB has an unexpected shape")
    return data


def _board_random_key(seed: Any, board: dict[str, Any]) -> str:
    raw = f"{seed}:{board.get('ats')}:{str(board.get('token')).lower()}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _balanced_interleave(groups: dict[str, list[dict[str, Any]]]) -> list[dict[str, Any]]:
    """Smooth weighted round-robin over per-ATS lists (Greenhouse 12 · Ashby 5 · Lever 3)."""
    queues = {ats: list(items) for ats, items in groups.items() if items}
    if not queues:
        return []
    out: list[dict[str, Any]] = []
    current = {ats: 0.0 for ats in queues}
    total_weight = sum(_ATS_BALANCE_WEIGHTS.get(ats, 1) for ats in queues) or 1
    while any(queues[ats] for ats in queues):
        for ats in queues:
            if queues[ats]:
                current[ats] += _ATS_BALANCE_WEIGHTS.get(ats, 1)
        best = max((ats for ats in queues if queues[ats]), key=lambda ats: current[ats])
        out.append(queues[best].pop(0))
        current[best] -= total_weight
    return out


def select_boards(inp: dict[str, Any], db: dict[str, Any], stats: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Resolve the boards this run will scan.

    * ``boards`` given → exactly those (``ats:token`` or a bare token looked up
      in the built-in DB); ``maxBoards`` does not truncate an explicit list.
    * ``boards`` empty → the built-in DB: filtered by ``ats``, ``industries`` and
      ``minJobCount``, ordered by ``boardSort`` (``largest`` = biggest boards first,
      ``balanced`` = ATS mix proportional to polite capacity, ``random`` = deterministic
      hash shuffle seeded by ``boardSeed``), Lever boards capped at ``maxLeverBoards``
      (0 = no cap) and the result capped at ``maxBoards`` (``0`` = all boards).
    """
    db_boards = db.get("boards") or []
    by_key = {(b["ats"], str(b["token"]).lower()): b for b in db_boards}
    out: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()

    def add(ats: str, token: str, company: str | None = None) -> None:
        key = (ats, token.lower())
        if key in seen:
            return
        seen.add(key)
        meta = by_key.get(key) or {}
        out.append(
            {
                "ats": ats,
                "token": token,
                "company": company or meta.get("company") or token,
                "jobCount": meta.get("jobCount"),
            }
        )

    if inp["boards"]:
        for spec in inp["boards"]:
            if ":" in spec and spec.split(":", 1)[0] in config.SUPPORTED_ATS:
                ats, token = spec.split(":", 1)
                if ats not in inp["ats"]:
                    continue  # filtered out by the `ats` selection
                meta = by_key.get((ats, token.lower()))
                add(ats, meta["token"] if meta else token, meta.get("company"))
            else:  # bare token → look up in the built-in DB (restricted to `ats`)
                candidates = [
                    b for b in db_boards
                    if str(b["token"]).lower() == spec.lower() and b["ats"] in inp["ats"]
                ]
                if not candidates:
                    raise InputError(
                        f"boards: bare token {spec!r} is not in the built-in board DB — "
                        f"use 'ats:token' (e.g. 'greenhouse:{spec}')"
                    )
                # prefer the ATS order the user selected
                candidates.sort(key=lambda b: inp["ats"].index(b["ats"]))
                board = candidates[0]
                add(board["ats"], board["token"], board.get("company"))
    else:
        candidates = [b for b in db_boards if b.get("ats") in inp["ats"]]
        industries = {str(i).strip().lower() for i in (inp.get("industries") or []) if str(i).strip()}
        if industries:
            candidates = [
                b for b in candidates if str(b.get("industry") or "").strip().lower() in industries
            ]
        min_jobs = int(inp.get("minJobCount") or 0)
        if min_jobs > 0:
            candidates = [b for b in candidates if int(b.get("jobCount") or 0) >= min_jobs]
        after_board_filters = len(candidates)

        max_lever = inp.get("maxLeverBoards")
        if max_lever is None:
            max_lever = config.DEFAULT_MAX_LEVER_BOARDS
        board_sort = inp.get("boardSort") or config.DEFAULT_BOARD_SORT

        def by_size(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
            return sorted(items, key=lambda b: -(b.get("jobCount") or 0))

        def cap_lever(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
            if not max_lever:
                return items
            kept: list[dict[str, Any]] = []
            lever_seen = 0
            for b in items:
                if b.get("ats") == "lever":
                    if lever_seen >= max_lever:
                        continue
                    lever_seen += 1
                kept.append(b)
            return kept

        if board_sort == "balanced":
            groups: dict[str, list[dict[str, Any]]] = {}
            for ats in config.SUPPORTED_ATS:
                groups[ats] = cap_lever(by_size([b for b in candidates if b.get("ats") == ats]))
            candidates = _balanced_interleave(groups)
        elif board_sort == "random":
            seed = inp.get("boardSeed", config.DEFAULT_BOARD_SEED)
            candidates = cap_lever(sorted(candidates, key=lambda b: _board_random_key(seed, b)))
        else:  # largest
            candidates = cap_lever(by_size(candidates))

        if inp["maxBoards"] and inp["maxBoards"] > 0:
            candidates = candidates[: inp["maxBoards"]]
        for board in candidates:
            add(board["ats"], board["token"], board.get("company"))
        if stats is not None:
            stats["candidatesAfterBoardFilters"] = after_board_filters
            stats["leverBoardsSelected"] = sum(1 for b in out if b["ats"] == "lever")
    return out


# --------------------------------------------------------------------------- #
# Filtering
# --------------------------------------------------------------------------- #
def _parse_iso(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _location_blob(record: dict[str, Any]) -> str:
    parts = [str(record.get("location") or "")]
    secondary = (record.get("rawMetadata") or {}).get("secondaryLocations")
    if isinstance(secondary, list):
        parts.extend(str(s) for s in secondary if s)
    return " ".join(p for p in parts if p)


def _search_blob(record: dict[str, Any]) -> str:
    parts = [
        str(record.get("title") or ""),
        str(record.get("company") or ""),
        str(record.get("department") or ""),
        str(record.get("team") or ""),
        _location_blob(record),
    ]
    description = record.get("descriptionText")
    if description:
        parts.append(str(description))
    return "\n".join(p for p in parts if p).lower()


def evaluate_filters(
    record: dict[str, Any], inp: dict[str, Any], now: datetime | None = None
) -> tuple[bool, str | None]:
    """Apply every input filter (canonical order) → ``(passes, first_failed_filter)``."""
    now = now or datetime.now(timezone.utc)
    blob = _search_blob(record)

    keywords = inp.get("keywords") or []
    if keywords and not any(k.lower() in blob for k in keywords):
        return False, "keywords"
    exclude = inp.get("excludeKeywords") or []
    if exclude and any(k.lower() in blob for k in exclude):
        return False, "excludeKeywords"

    locations = inp.get("locations") or []
    if locations:
        loc_blob = _location_blob(record).lower()
        if not any(loc.lower() in loc_blob for loc in locations):
            return False, "locations"

    if inp.get("remoteOnly") and record.get("isRemote") is not True:
        return False, "remoteOnly"

    levels = inp.get("experienceLevels") or []
    if levels and (record.get("experienceLevel") or "unspecified") not in levels:
        return False, "experienceLevels"

    max_years = inp.get("maxYearsRequired")
    if max_years is not None:
        record_max = record.get("maxYearsRequired")
        if record_max is not None:
            if record_max > max_years:
                return False, "maxYearsRequired"
        elif (record.get("experienceLevel") or "unspecified") not in ("entry", "intern"):
            # no explicit year requirement: keep only roles classified entry/intern
            return False, "maxYearsRequired"

    if inp.get("salaryOnly") and record.get("salaryMin") is None and record.get("salaryMax") is None:
        return False, "salaryOnly"

    min_salary = inp.get("minSalaryUsd")
    if min_salary is not None:
        top = record.get("salaryUsdMax") if record.get("salaryUsdMax") is not None else record.get("salaryUsdMin")
        if top is None or float(top) < float(min_salary):
            return False, "minSalaryUsd"

    posted_days = inp.get("postedWithinDays")
    if posted_days is not None:
        posted = _parse_iso(record.get("postedAt"))
        if posted is None or posted < now - timedelta(days=int(posted_days)):
            return False, "postedWithinDays"

    if inp.get("visaFriendlyOnly") and (record.get("visaSponsorship") or "unknown") != "sponsored":
        return False, "visaFriendlyOnly"

    role_categories = [c.lower() for c in (inp.get("roleCategories") or [])]
    if role_categories and (record.get("roleCategory") or "other") not in role_categories:
        return False, "roleCategories"

    return True, None


def passes_filters(record: dict[str, Any], inp: dict[str, Any], now: datetime | None = None) -> bool:
    """Apply every input filter to one normalised record."""
    ok, _reason = evaluate_filters(record, inp, now)
    return ok


def evaluate_filters_cheap(
    record: dict[str, Any], inp: dict[str, Any], now: datetime | None = None
) -> tuple[str, str | None]:
    """First filter pass on a record built with ``deep=False``.

    Returns ``("reject", reason)``, ``("accept", None)`` when every filter is decided
    exactly, or ``("deep", None)`` when a description-dependent filter needs the deep pass
    (experience years, salary text fallback, visa sponsorship). The order is the same as
    :func:`evaluate_filters` so the rejection reason is the first failed filter.
    """
    now = now or datetime.now(timezone.utc)
    blob = _search_blob(record)
    undecided = False

    keywords = inp.get("keywords") or []
    if keywords and not any(k.lower() in blob for k in keywords):
        return "reject", "keywords"
    exclude = inp.get("excludeKeywords") or []
    if exclude and any(k.lower() in blob for k in exclude):
        return "reject", "excludeKeywords"
    locations = inp.get("locations") or []
    if locations:
        loc_blob = _location_blob(record).lower()
        if not any(loc.lower() in loc_blob for loc in locations):
            return "reject", "locations"
    if inp.get("remoteOnly") and record.get("isRemote") is not True:
        return "reject", "remoteOnly"

    levels = inp.get("experienceLevels") or []
    if levels:
        level = record.get("experienceLevel") or "unspecified"
        if level == "unspecified":
            undecided = True  # the description may still classify it
        elif level not in levels:
            return "reject", "experienceLevels"

    max_years = inp.get("maxYearsRequired")
    if max_years is not None:
        record_max = record.get("maxYearsRequired")
        if record_max is not None:
            if record_max > max_years:
                return "reject", "maxYearsRequired"
        elif (record.get("experienceLevel") or "unspecified") not in ("entry", "intern"):
            undecided = True  # years may still show up in the description

    if inp.get("salaryOnly") and record.get("salaryMin") is None and record.get("salaryMax") is None:
        undecided = True  # description text may still publish a salary

    min_salary = inp.get("minSalaryUsd")
    if min_salary is not None:
        top = record.get("salaryUsdMax") if record.get("salaryUsdMax") is not None else record.get("salaryUsdMin")
        if top is None:
            undecided = True
        elif float(top) < float(min_salary):
            return "reject", "minSalaryUsd"

    posted_days = inp.get("postedWithinDays")
    if posted_days is not None:
        posted = _parse_iso(record.get("postedAt"))
        if posted is None or posted < now - timedelta(days=int(posted_days)):
            return "reject", "postedWithinDays"

    if inp.get("visaFriendlyOnly"):
        visa = record.get("visaSponsorship") or "unknown"
        if visa == "unknown":
            undecided = True
        elif visa != "sponsored":
            return "reject", "visaFriendlyOnly"

    role_categories = [c.lower() for c in (inp.get("roleCategories") or [])]
    if role_categories and (record.get("roleCategory") or "other") not in role_categories:
        return "reject", "roleCategories"

    if undecided:
        return "deep", None
    return "accept", None


def filter_signature_payload(inp: dict[str, Any]) -> dict[str, Any]:
    """The filters that change which jobs match (used for the watch snapshot)."""
    return {
        key: inp.get(key)
        for key in (
            "ats",
            "keywords",
            "excludeKeywords",
            "locations",
            "remoteOnly",
            "experienceLevels",
            "maxYearsRequired",
            "salaryOnly",
            "minSalaryUsd",
            "postedWithinDays",
            "visaFriendlyOnly",
            "roleCategories",
            "includeDescription",
        )
    }


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _sort_by_posted(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(records, key=lambda r: (r.get("postedAt") or ""), reverse=True)


# --------------------------------------------------------------------------- #
# Pipeline
# --------------------------------------------------------------------------- #
class AtsJobsPipeline:
    """One run of the Actor, independent of the Apify SDK (callbacks injected)."""

    def __init__(
        self,
        inp: dict[str, Any],
        *,
        push_record: Callable[[dict[str, Any]], Awaitable[None]],
        kv_get: Callable[[str], Awaitable[Any]] | None = None,
        kv_set: Callable[[str, Any], Awaitable[None]] | None = None,
        log: Callable[[str], None] | None = None,
        client: AtsHttpClient | None = None,
        boards_db: dict[str, Any] | None = None,
        plan: dict[str, Any] | None = None,
        now: datetime | None = None,
        client_factory: Callable[[], AtsHttpClient] | None = None,
    ) -> None:
        self.inp = inp
        self.push_record = push_record
        self.kv_get = kv_get
        self.kv_set = kv_set
        self.log = log or (lambda _m: None)
        self.client = client
        self.client_factory = client_factory
        self.boards_db = boards_db
        self.plan = plan
        self.now = now
        self.emitted: list[dict[str, Any]] = []

    async def run(self) -> dict[str, Any]:
        started_dt = datetime.now(timezone.utc)
        started = time.monotonic()
        now_dt = self.now or started_dt
        now_iso = _iso(now_dt)
        inp = self.inp

        plan = self.plan or config.detect_user_plan()
        cap = apply_plan_cap(inp["maxResults"], inp["freeTierMaxResults"], plan)

        db = self.boards_db if self.boards_db is not None else load_boards_db()
        sel_stats: dict[str, Any] = {}
        boards = select_boards(inp, db, sel_stats)
        errors: list[dict[str, Any]] = []
        warnings: list[str] = []

        rejections: dict[str, int] = {reason: 0 for reason in config.FILTER_REASONS}
        deep_filters = has_deep_filters(inp)
        board_meta = {f"{b['ats']}:{b['token']}": b for b in boards}
        outcomes: dict[str, bool] = {}
        failed_boards: list[dict[str, Any]] = []
        candidates: list[tuple[dict[str, Any], dict[str, Any], str]] = []
        jobs_scanned = 0
        processed_boards = 0

        # Early stop (search mode, built-in DB selection, cheap filters only): stop
        # fetching once maxResults matches were collected from enough boards.
        min_boards_before_stop = min(
            len(boards), max(config.EARLY_STOP_MIN_BOARDS, len(boards) // 2)
        )
        early_stop_enabled = bool(
            inp.get("earlyStop", True)
            and inp["mode"] == "search"
            and not inp["boards"]
            and not deep_filters
            and len(boards) > config.EARLY_STOP_MIN_BOARDS
        )
        early_stopped = False

        def process_result(result: Any) -> None:
            nonlocal jobs_scanned, processed_boards
            processed_boards += 1
            key = f"{result.ats}:{result.token}"
            if not result.ok:
                outcomes[key] = False
                failed_boards.append(
                    {"ats": result.ats, "token": result.token, "error": result.error, "statusCode": result.status_code}
                )
                return
            company = (board_meta.get(key) or {}).get("company") or result.token
            try:
                for raw in result.jobs:
                    # Cheap first pass: structured / title-level fields only. The
                    # description-text analysis runs later, and only where needed.
                    record = normalize_job(
                        result.ats,
                        result.token,
                        company,
                        raw,
                        include_description=inp["includeDescription"],
                        scraped_at=now_iso,
                        now=now_dt,
                        deep=False,
                    )
                    if record is None:
                        continue
                    jobs_scanned += 1
                    status, reason = evaluate_filters_cheap(record, inp, now_dt)
                    if status == "reject":
                        rejections[reason] = rejections.get(reason, 0) + 1
                        continue
                    candidates.append((record, raw, result.ats))
                outcomes[key] = True
            except Exception as exc:  # a broken board payload must not kill the run
                outcomes[key] = False
                error = f"normalization failed: {type(exc).__name__}: {exc}"
                errors.append({"ats": result.ats, "token": result.token, "error": error})
                failed_boards.append(
                    {"ats": result.ats, "token": result.token, "error": error, "statusCode": result.status_code}
                )

        def on_result(result: Any) -> bool:
            nonlocal early_stopped
            process_result(result)
            if (
                early_stop_enabled
                and processed_boards >= min_boards_before_stop
                and len(candidates) >= cap["maxResults"]
            ):
                early_stopped = True
                return True
            return False

        own_client: AtsHttpClient | None = None
        client = self.client
        if boards:
            if client is None:
                own_client = (self.client_factory or AtsHttpClient)()
                client = own_client
            try:
                fetch_boards(
                    client,
                    boards,
                    include_description=inp["includeDescription"],
                    on_result=on_result,
                )
            finally:
                if own_client is not None:
                    own_client.close()
        else:
            warnings.append("No boards selected — check the ats / boards / maxBoards inputs.")

        # ---- deep pass: description-text analysis -----------------------------
        # Needed for every candidate when a description-dependent filter is on
        # (experience / salary / visa) or in watch mode (snapshot fields); otherwise
        # only the rows that will actually be emitted are deepened. During the filter
        # pass only the parts the active filters need are computed.
        need_experience = bool(inp.get("experienceLevels")) or inp.get("maxYearsRequired") is not None
        need_salary = bool(inp.get("salaryOnly")) or inp.get("minSalaryUsd") is not None
        need_enrichment = bool(inp.get("visaFriendlyOnly"))
        deep_filter_pass = deep_filters or inp["mode"] == "watch"
        if inp["mode"] == "watch":
            need_experience = need_salary = need_enrichment = True
        deep_ready = deep_filter_pass and need_experience and need_salary and need_enrichment
        matched_pairs: list[tuple[dict[str, Any], dict[str, Any], str]] = []
        if candidates and deep_filter_pass:
            for record, raw, ats in candidates:
                deepen_record(
                    record, ats, raw, now=now_dt,
                    experience=need_experience, salary=need_salary, enrichment=need_enrichment,
                )
                ok, reason = evaluate_filters(record, inp, now_dt)
                if ok:
                    matched_pairs.append((record, raw, ats))
                elif reason:
                    rejections[reason] = rejections.get(reason, 0) + 1
        else:
            matched_pairs = candidates

        matched_pairs.sort(key=lambda pair: (pair[0].get("postedAt") or ""), reverse=True)
        matched = [pair[0] for pair in matched_pairs]

        state_summary: dict[str, Any] | None = None
        if inp["mode"] == "search":
            rows_pairs = matched_pairs[: cap["maxResults"]]
            if not deep_ready:
                for record, raw, ats in rows_pairs:
                    # fill whichever deep parts the filter pass did not need
                    deepen_record(
                        record, ats, raw, now=now_dt,
                        experience=not need_experience,
                        salary=not need_salary,
                        enrichment=not need_enrichment,
                    )
            rows = [pair[0] for pair in rows_pairs]
            skipped = len(matched) - len(rows)
            for record in rows:
                record["changeType"] = "SEARCH"
                record["changedFields"] = []
                record["firstSeen"] = None
                record["lastSeen"] = now_iso
                record["closedAt"] = None
                record["isActive"] = True
            counts = {
                "jobsScanned": jobs_scanned,
                "matched": len(matched),
                "recordsEmitted": len(rows),
                "new": 0,
                "updated": 0,
                "unchanged": 0,
                "closed": 0,
                "rowsSkippedByCap": skipped,
                "filterRejections": rejections,
            }
        else:  # watch
            prev_state: dict[str, Any] | None = None
            if self.kv_get is not None:
                loaded = await self.kv_get(inp["snapshotKey"])
                if isinstance(loaded, dict):
                    prev_state = loaded
            first_run = prev_state is None or prev_state.get("updatedAt") is None
            board_keys = [f"{b['ats']}:{b['token']}" for b in boards]
            sig = filter_signature(filter_signature_payload(inp), board_keys)
            prev_sig = (prev_state or {}).get("filterSignature")
            filter_changed = bool(prev_state) and prev_sig not in (None, sig)

            events, new_state, wcounts = diff_and_update(
                matched,
                prev_state,
                board_outcomes=outcomes,
                scanned_boards=set(board_keys),
                filter_sig=sig,
                now=now_dt,
            )
            active_events = _sort_by_posted([e for e in events if e.get("changeType") != "CLOSED"])
            closed_events = sorted(
                (e for e in events if e.get("changeType") == "CLOSED"), key=lambda r: str(r.get("recordId") or "")
            )
            ordered = active_events + closed_events

            baseline_mode = first_run and inp["firstRunMode"] == "baseline"
            to_emit = [] if baseline_mode else ordered
            rows = to_emit[: cap["maxResults"]]
            skipped = len(to_emit) - len(rows)
            for record in rows:
                if record.get("changeType") != "CLOSED":
                    record["closedAt"] = None
                    record["isActive"] = True

            if self.kv_set is not None:
                await self.kv_set(inp["snapshotKey"], new_state)

            if filter_changed:
                warnings.append(
                    "Filters or scanned boards changed since the previous snapshot — snapshot reset, no CLOSED rows emitted this run."
                )
            state_summary = {
                "snapshotKey": inp["snapshotKey"],
                "saved": self.kv_set is not None,
                "previousRecords": len((prev_state or {}).get("records") or {}),
                "newRecords": len(new_state.get("records") or {}),
                "firstRun": first_run,
                "firstRunMode": inp["firstRunMode"],
                "baselineMode": baseline_mode,
                "suppressedByBaseline": len(ordered) if baseline_mode else 0,
                "filterChanged": filter_changed,
            }
            counts = {
                "jobsScanned": jobs_scanned,
                "matched": len(matched),
                "recordsEmitted": len(rows),
                "new": wcounts.get("new", 0),
                "updated": wcounts.get("updated", 0),
                "unchanged": wcounts.get("unchanged", 0),
                "closed": wcounts.get("closed", 0),
                "rowsSkippedByCap": skipped,
                "suppressedByBaseline": len(ordered) if baseline_mode else 0,
                "filterRejections": rejections,
            }

        for record in rows:
            await self.push_record(record)
        self.emitted = rows

        finished_dt = datetime.now(timezone.utc)
        duration = round(time.monotonic() - started, 2)
        fetched_ok = sum(1 for ok in outcomes.values() if ok)
        rejected_bits = ", ".join(f"{k}={v}" for k, v in rejections.items() if v) or "none"
        watch_bits = ""
        if inp["mode"] == "watch":
            watch_bits = f" new={counts['new']} updated={counts['updated']} closed={counts['closed']}"
        self.log(
            f"emitted {len(rows)} row(s) from {processed_boards} of {len(boards)} board(s): "
            f"{counts['jobsScanned']} scanned, {counts['matched']} matched"
        )
        self.log(
            f"RUN_SUMMARY preset={inp['preset']} mode={inp['mode']} boards={len(boards)} processed={processed_boards} "
            f"ok={fetched_ok} failed={len(failed_boards)} jobsScanned={jobs_scanned} matched={len(matched)} "
            f"emitted={len(rows)}{watch_bits} | rejected: {rejected_bits} | duration={duration}s"
        )

        summary: dict[str, Any] = {
            "actor": config.ACTOR_NAME,
            "actorVersion": config.ACTOR_VERSION,
            "startedAt": _iso(started_dt),
            "finishedAt": _iso(finished_dt),
            "durationSeconds": duration,
            "preset": {"name": inp["preset"], "fields": sorted((PRESETS.get(inp["preset"]) or {}).keys())},
            "mode": inp["mode"],
            "firstRunMode": inp["firstRunMode"],
            "ats": inp["ats"],
            "boards": {
                "requested": len(boards),
                "processed": processed_boards,
                "fetchedOk": fetched_ok,
                "failed": len(failed_boards),
                "failedBoards": failed_boards[:25],
                "skippedByEarlyStop": max(0, len(boards) - processed_boards),
                "byAts": {ats: sum(1 for b in boards if b["ats"] == ats) for ats in config.SUPPORTED_ATS},
                "selection": {
                    "strategy": inp["boardSort"],
                    "industries": inp["industries"],
                    "minJobCount": inp["minJobCount"],
                    "maxLeverBoards": inp["maxLeverBoards"],
                    "boardSeed": inp["boardSeed"],
                    "candidatesAfterBoardFilters": sel_stats.get("candidatesAfterBoardFilters"),
                    "leverBoardsSelected": sel_stats.get("leverBoardsSelected"),
                },
            },
            "earlyStop": {
                "enabled": early_stop_enabled,
                "triggered": early_stopped,
                "minBoards": min_boards_before_stop,
            },
            "counts": counts,
            "chargeEvents": count_charge_events(rows),
            "planLimits": cap,
            "filters": {
                "keywords": inp["keywords"],
                "excludeKeywords": inp["excludeKeywords"],
                "locations": inp["locations"],
                "remoteOnly": inp["remoteOnly"],
                "experienceLevels": inp["experienceLevels"],
                "maxYearsRequired": inp["maxYearsRequired"],
                "salaryOnly": inp["salaryOnly"],
                "minSalaryUsd": inp["minSalaryUsd"],
                "postedWithinDays": inp["postedWithinDays"],
                "visaFriendlyOnly": inp["visaFriendlyOnly"],
                "roleCategories": inp["roleCategories"],
                "includeDescription": inp["includeDescription"],
            },
            "state": state_summary,
            "notification": None,
            "errors": errors,
            "warnings": warnings,
            "disclaimer": config.DISCLAIMER,
        }

        if inp["webhookUrl"]:
            event_name = f"{inp['mode']} run"
            payload = build_payload(inp["webhookUrl"], event=event_name, summary=summary, changed_rows=rows)
            result = await asyncio.to_thread(post_webhook, inp["webhookUrl"], payload)
            summary["notification"] = {
                "ok": bool(result.get("ok")),
                "statusCode": result.get("statusCode"),
                "error": result.get("error"),
                "urlRedacted": redact_url(inp["webhookUrl"]),
            }
            if not result.get("ok"):
                warnings.append(f"webhook notification failed: {result.get('error')}")

        return summary
