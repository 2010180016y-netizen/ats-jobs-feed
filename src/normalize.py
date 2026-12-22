"""Normalisation of Greenhouse, Lever and Ashby payloads into one schema.

One job row looks the same regardless of the source ATS:

``id`` · ``ats`` · ``boardToken`` · ``company`` · ``title`` · ``url`` ·
``location`` · ``isRemote`` · ``workplaceType`` · ``department`` · ``team`` ·
``employmentType`` · ``postedAt`` · ``updatedAt`` · ``descriptionText`` ·
``experienceLevel`` · ``maxYearsRequired`` · ``minYearsRequired`` ·
``salaryMin`` · ``salaryMax`` · ``salaryCurrency`` · ``salaryPeriod`` ·
``salaryRaw`` · ``salaryUsdMin`` · ``salaryUsdMax`` · ``salarySource`` ·
``rawMetadata``

Plus the stable ``recordId`` (``ats:boardToken:jobId``) and provenance fields
(``dataSource``, ``scrapedAt``). Watch-mode fields (``changeType``,
``changedFields``, ``firstSeen``, ``lastSeen``, ``closedAt``) are added later
by :mod:`src.watch`.
"""

from __future__ import annotations

import html
import re
from datetime import datetime, timezone
from typing import Any

from .compensation import extract_compensation
from .enrichment import (
    board_url,
    classify_role,
    extract_skills,
    extract_visa_sponsorship,
    is_fresh,
    posted_age_days,
)
from .experience import extract_experience

# --------------------------------------------------------------------------- #
# Text helpers
# --------------------------------------------------------------------------- #
_SCRIPT_STYLE_RE = re.compile(r"<(script|style)[^>]*>.*?</\1>", re.I | re.S)
_BLOCK_TAG_RE = re.compile(
    r"</?(?:p|div|br|hr|li|ul|ol|h[1-6]|tr|td|th|table|section|article|blockquote|pre)[^>]*>", re.I
)
_TAG_RE = re.compile(r"<[^>]+>")
_INLINE_WS_RE = re.compile(r"[ \t\r\f\v]+")
_MULTI_NL_RE = re.compile(r"\n{3,}")


def strip_html(value: Any) -> str:
    """Convert an HTML (or entity-encoded HTML) description into clean text.

    Greenhouse sends its ``content`` field HTML-entity-encoded (``&lt;p&gt;``),
    so the text is unescaped *before* tag stripping. Lists become ``- `` lines.
    """
    if value is None:
        return ""
    text = str(value)
    if not text:
        return ""
    for _ in range(2):
        if "&lt;" in text or "&gt;" in text or "&#" in text or "&amp;" in text:
            text = html.unescape(text)
    text = _SCRIPT_STYLE_RE.sub(" ", text)
    text = re.sub(r"<li[^>]*>", "\n- ", text, flags=re.I)
    text = _BLOCK_TAG_RE.sub("\n", text)
    text = _TAG_RE.sub(" ", text)
    text = html.unescape(text)
    text = text.replace("\xa0", " ").replace("\u200b", "").replace("\u2028", "\n")
    lines = [_INLINE_WS_RE.sub(" ", line).strip() for line in text.splitlines()]
    text = "\n".join(line for line in lines if line)
    return _MULTI_NL_RE.sub("\n\n", text).strip()


def _iso(value: Any) -> str | None:
    """Convert ISO strings or epoch ms/sec numbers to an ISO-8601 UTC string."""
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        ts = float(value)
        if ts > 1e11:  # milliseconds (Lever createdAt)
            ts /= 1000.0
        try:
            return datetime.fromtimestamp(ts, tz=timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
        except (OverflowError, OSError, ValueError):
            return None
    text = str(value).strip()
    if not text:
        return None
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _truncate(value: Any, max_len: int = 300) -> Any:
    """Recursively cut long strings so rawMetadata stays compact."""
    if isinstance(value, str):
        return value if len(value) <= max_len else value[:max_len] + "…"
    if isinstance(value, list):
        return [_truncate(v, max_len) for v in value[:50]]
    if isinstance(value, dict):
        return {str(k): _truncate(v, max_len) for k, v in list(value.items())[:50]}
    return value


def _join_names(items: Any) -> str | None:
    if not items:
        return None
    names: list[str] = []
    if isinstance(items, list):
        for item in items:
            if isinstance(item, dict):
                name = item.get("name") or item.get("location")
                if name:
                    names.append(str(name).strip())
            elif item:
                names.append(str(item).strip())
    elif isinstance(items, str):
        names.append(items.strip())
    names = [n for n in names if n]
    return ", ".join(names) if names else None


# --------------------------------------------------------------------------- #
# Workplace / remote derivation
# --------------------------------------------------------------------------- #
_REMOTE_RE = re.compile(r"\b(remote|remotely|work\s+from\s+home|wfh|anywhere|distributed|telecommute|telework)\b", re.I)
_HYBRID_RE = re.compile(r"\bhybrid\b", re.I)
_WORKPLACE_MAP = {
    "remote": "remote",
    "hybrid": "hybrid",
    "onsite": "on-site",
    "on-site": "on-site",
    "on site": "on-site",
    "in-office": "on-site",
    "in office": "on-site",
    "office": "on-site",
    "unspecified": "unknown",
}


def derive_workplace(
    location: str | None, explicit_workplace: Any = None, explicit_remote: Any = None
) -> tuple[bool, str]:
    """Return ``(isRemote, workplaceType)`` from explicit fields + location text."""
    explicit = _WORKPLACE_MAP.get(str(explicit_workplace or "").strip().lower())
    loc = str(location or "")
    loc_remote = bool(_REMOTE_RE.search(loc))
    loc_hybrid = bool(_HYBRID_RE.search(loc))

    if explicit == "remote":
        workplace = "remote"
    elif explicit == "hybrid":
        workplace = "hybrid"
    elif explicit == "on-site":
        workplace = "on-site"
    elif loc_remote:
        workplace = "remote"
    elif loc_hybrid:
        workplace = "hybrid"
    elif loc.strip():
        workplace = "on-site"
    else:
        workplace = "unknown"

    if explicit_remote is True:
        is_remote = True
        if workplace in ("unknown", "on-site"):
            workplace = "remote"
    elif explicit_remote is False:
        is_remote = False  # an explicit "not remote" flag wins over location wording
    else:
        is_remote = workplace == "remote" or loc_remote
    if workplace == "remote":
        is_remote = True
    return is_remote, workplace


# --------------------------------------------------------------------------- #
# Per-ATS normalisers
# --------------------------------------------------------------------------- #
def _gh_metadata_value(metadata: Any, *name_needles: str) -> str | None:
    """Read a custom Greenhouse metadata field (e.g. employment type)."""
    if not isinstance(metadata, list):
        return None
    for entry in metadata:
        if not isinstance(entry, dict):
            continue
        name = str(entry.get("name") or "").lower()
        if any(n in name for n in name_needles):
            value = entry.get("value")
            if isinstance(value, list):
                value = ", ".join(str(v) for v in value if v)
            if value not in (None, ""):
                return str(value).strip()
    return None


def _from_greenhouse(token: str, company: str, raw: dict[str, Any], *, include_description: bool) -> dict[str, Any]:
    description = strip_html(raw.get("content")) if include_description and raw.get("content") else ""
    if not description and raw.get("content") and not include_description:
        description = ""  # not requested — do not pay for it in the output
    location = _join_names((raw.get("location") or {}).get("name") if isinstance(raw.get("location"), dict) else raw.get("location"))
    is_remote, workplace = derive_workplace(location)
    departments = raw.get("departments") or []
    department = _join_names(departments)
    offices = _join_names(raw.get("offices"))
    employment_type = _gh_metadata_value(raw.get("metadata"), "employment type", "job type", "worker type")
    title = str(raw.get("title") or "").strip()
    job_id = str(raw.get("id"))
    return {
        "id": job_id,
        "recordId": f"greenhouse:{token}:{job_id}",
        "ats": "greenhouse",
        "boardToken": token,
        "company": (str(raw.get("company_name") or "").strip() or company),
        "title": title,
        "url": raw.get("absolute_url") or None,
        "location": location,
        "isRemote": is_remote,
        "workplaceType": workplace,
        "department": department,
        "team": None,
        "employmentType": employment_type,
        "postedAt": _iso(raw.get("first_published") or raw.get("updated_at")),
        "updatedAt": _iso(raw.get("updated_at")),
        "descriptionText": description or None,
        "rawMetadata": _truncate(
            {
                "requisitionId": raw.get("requisition_id"),
                "internalJobId": raw.get("internal_job_id"),
                "education": raw.get("education"),
                "language": raw.get("language"),
                "applicationDeadline": raw.get("application_deadline"),
                "firstPublished": raw.get("first_published"),
                "updatedAt": raw.get("updated_at"),
                "departments": departments,
                "offices": raw.get("offices"),
                "officeNames": offices,
                "payInputRanges": raw.get("pay_input_ranges"),
                "metadata": raw.get("metadata"),
            }
        ),
    }


def _from_lever(token: str, company: str, raw: dict[str, Any], *, include_description: bool) -> dict[str, Any]:
    categories = raw.get("categories") if isinstance(raw.get("categories"), dict) else {}
    location = categories.get("location")
    if not location:
        location = _join_names(categories.get("allLocations"))
    if isinstance(location, list):
        location = _join_names(location)
    location = str(location).strip() if location else None

    parts: list[str] = []
    if include_description:
        if raw.get("descriptionPlain"):
            parts.append(str(raw["descriptionPlain"]).strip())
        lists = raw.get("lists")
        if isinstance(lists, list):
            for item in lists:
                if not isinstance(item, dict):
                    continue
                text = str(item.get("text") or "").strip()
                content = strip_html(item.get("content"))
                if text or content:
                    parts.append(f"{text}\n{content}".strip())
        if raw.get("additionalPlain"):
            parts.append(str(raw["additionalPlain"]).strip())
    description = "\n\n".join(p for p in parts if p)

    is_remote, workplace = derive_workplace(location, raw.get("workplaceType"))
    title = str(raw.get("text") or "").strip()
    job_id = str(raw.get("id"))
    return {
        "id": job_id,
        "recordId": f"lever:{token}:{job_id}",
        "ats": "lever",
        "boardToken": token,
        "company": company,
        "title": title,
        "url": raw.get("hostedUrl") or raw.get("applyUrl") or None,
        "location": location,
        "isRemote": is_remote,
        "workplaceType": workplace,
        "department": categories.get("department") or None,
        "team": categories.get("team") or None,
        "employmentType": categories.get("commitment") or None,
        "postedAt": _iso(raw.get("createdAt")),
        "updatedAt": None,
        "descriptionText": description or None,
        "rawMetadata": _truncate(
            {
                "categories": categories,
                "workplaceType": raw.get("workplaceType"),
                "country": raw.get("country"),
                "createdAt": raw.get("createdAt"),
                "salaryRange": raw.get("salaryRange"),
                "applyUrl": raw.get("applyUrl"),
            }
        ),
    }


_ASHBY_EMPLOYMENT = {
    "fulltime": "Full-time",
    "full-time": "Full-time",
    "parttime": "Part-time",
    "part-time": "Part-time",
    "intern": "Internship",
    "internship": "Internship",
    "contract": "Contract",
    "temporary": "Temporary",
    "volunteer": "Volunteer",
}


def _from_ashby(token: str, company: str, raw: dict[str, Any], *, include_description: bool) -> dict[str, Any]:
    description = ""
    if include_description:
        if raw.get("descriptionPlain"):
            description = str(raw["descriptionPlain"]).strip()
        elif raw.get("descriptionHtml"):
            description = strip_html(raw.get("descriptionHtml"))

    location = raw.get("location") or None
    if isinstance(location, dict):
        location = location.get("location") or None
    secondary = [s.get("location") for s in (raw.get("secondaryLocations") or []) if isinstance(s, dict) and s.get("location")]
    is_remote, workplace = derive_workplace(location, raw.get("workplaceType"), raw.get("isRemote"))
    employment = raw.get("employmentType")
    employment_norm = _ASHBY_EMPLOYMENT.get(str(employment or "").strip().lower(), employment)
    title = str(raw.get("title") or "").strip()
    job_id = str(raw.get("id"))
    compensation = raw.get("compensation") if isinstance(raw.get("compensation"), dict) else {}
    return {
        "id": job_id,
        "recordId": f"ashby:{token}:{job_id}",
        "ats": "ashby",
        "boardToken": token,
        "company": company,
        "title": title,
        "url": raw.get("jobUrl") or None,
        "location": location,
        "isRemote": is_remote,
        "workplaceType": workplace,
        "department": raw.get("department") or None,
        "team": raw.get("team") or None,
        "employmentType": employment_norm or None,
        "postedAt": _iso(raw.get("publishedAt")),
        "updatedAt": None,
        "descriptionText": description or None,
        "rawMetadata": _truncate(
            {
                "employmentTypeRaw": employment,
                "secondaryLocations": secondary,
                "publishedAt": raw.get("publishedAt"),
                "isListed": raw.get("isListed"),
                "applyUrl": raw.get("applyUrl"),
                "isRemoteRaw": raw.get("isRemote"),
                "workplaceTypeRaw": raw.get("workplaceType"),
                "compensationTierSummary": compensation.get("compensationTierSummary"),
                "scrapeableCompensationSalarySummary": compensation.get("scrapeableCompensationSalarySummary"),
            }
        ),
    }


# --------------------------------------------------------------------------- #
# Enrichment (v1.1.0): visa sponsorship, role category, skills, age, board URL
# --------------------------------------------------------------------------- #
def _apply_enrichment(record: dict[str, Any], text: str | None, now: datetime | None) -> None:
    """Fill the v1.1.0 enrichment fields on one record (cheap: title/department only when
    ``text`` is None; the description is passed only in the deep pass)."""
    now_dt = now or datetime.now(timezone.utc)
    record["roleCategory"] = classify_role(record.get("title"), record.get("department"), record.get("team"))
    record["skills"] = extract_skills(record.get("title"), text)
    record["visaSponsorship"] = extract_visa_sponsorship(text) if text else "unknown"
    age = posted_age_days(record.get("postedAt"), now_dt)
    record["postedAgeDays"] = age
    record["isFresh"] = is_fresh(age)


# --------------------------------------------------------------------------- #
# Unified entry point
# --------------------------------------------------------------------------- #
def normalize_job(
    ats: str,
    token: str,
    company: str,
    raw: dict[str, Any],
    *,
    include_description: bool = True,
    scraped_at: str | None = None,
    now: datetime | None = None,
    deep: bool = True,
) -> dict[str, Any] | None:
    """Normalise one raw posting from any supported ATS.

    ``deep=False`` is the cheap first pass used by the pipeline: it skips the expensive
    description-text analysis (year requirements, entry wording, salary text fallback,
    skills, visa sponsorship) and keeps only structured / title-level fields. Call
    :func:`deepen_record` on the survivors to fill the full fields.
    """
    if not isinstance(raw, dict):
        return None
    if ats == "greenhouse":
        record = _from_greenhouse(token, company, raw, include_description=include_description)
    elif ats == "lever":
        record = _from_lever(token, company, raw, include_description=include_description)
    elif ats == "ashby":
        if raw.get("isListed") is False:  # hidden posting — not part of the public board
            return None
        record = _from_ashby(token, company, raw, include_description=include_description)
    else:
        return None

    record["boardUrl"] = board_url(ats, token)

    # Analysis text: Ashby/Lever descriptions arrive with the listing, so they
    # are used for experience & salary extraction even when the description is
    # not included in the emitted record; Greenhouse only has it with content=true.
    analysis_text: str | None = None
    if deep:
        analysis_text = record.get("descriptionText")
        if not analysis_text and ats in ("lever", "ashby"):
            analysis_text = _analysis_text(ats, raw)

    exp = extract_experience(record.get("title"), analysis_text)
    record["experienceLevel"] = exp["experienceLevel"]
    record["minYearsRequired"] = exp["minYearsRequired"]
    record["maxYearsRequired"] = exp["maxYearsRequired"]

    salary = extract_compensation(ats, raw, analysis_text)
    record.update(
        {
            "salaryMin": salary.get("salaryMin"),
            "salaryMax": salary.get("salaryMax"),
            "salaryCurrency": salary.get("salaryCurrency"),
            "salaryPeriod": salary.get("salaryPeriod"),
            "salaryRaw": salary.get("salaryRaw"),
            "salaryUsdMin": salary.get("salaryUsdMin"),
            "salaryUsdMax": salary.get("salaryUsdMax"),
            "salarySource": salary.get("salarySource"),
        }
    )
    _apply_enrichment(record, analysis_text, now)

    record["dataSource"] = f"{ats}_public_api"
    record["scrapedAt"] = scraped_at or datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    record["experienceSignals"] = exp.get("experienceSignals") or []
    return record


def deepen_record(
    record: dict[str, Any],
    ats: str,
    raw: dict[str, Any] | None,
    *,
    now: datetime | None = None,
    experience: bool = True,
    salary: bool = True,
    enrichment: bool = True,
) -> dict[str, Any]:
    """Second pass: fill the description-driven fields on a record built with ``deep=False``.

    Re-runs experience extraction, compensation (text fallback) and the text enrichment
    (skills, visa sponsorship). The three parts can be selected individually so the filter
    pass pays only for what its active filters need. Idempotent.
    """
    if not isinstance(raw, dict):
        return record
    analysis_text = record.get("descriptionText")
    if not analysis_text and ats in ("lever", "ashby"):
        analysis_text = _analysis_text(ats, raw)

    if experience:
        exp = extract_experience(record.get("title"), analysis_text)
        record["experienceLevel"] = exp["experienceLevel"]
        record["minYearsRequired"] = exp["minYearsRequired"]
        record["maxYearsRequired"] = exp["maxYearsRequired"]
        record["experienceSignals"] = exp.get("experienceSignals") or []

    if salary:
        salary_out = extract_compensation(ats, raw, analysis_text)
        record.update(
            {
                "salaryMin": salary_out.get("salaryMin"),
                "salaryMax": salary_out.get("salaryMax"),
                "salaryCurrency": salary_out.get("salaryCurrency"),
                "salaryPeriod": salary_out.get("salaryPeriod"),
                "salaryRaw": salary_out.get("salaryRaw"),
                "salaryUsdMin": salary_out.get("salaryUsdMin"),
                "salaryUsdMax": salary_out.get("salaryUsdMax"),
                "salarySource": salary_out.get("salarySource"),
            }
        )
    if enrichment:
        _apply_enrichment(record, analysis_text, now)
    return record

def _analysis_text(ats: str, raw: dict[str, Any]) -> str | None:
    """Description text used for analysis when it is not echoed in the record."""
    if ats == "lever":
        parts: list[str] = []
        if raw.get("descriptionPlain"):
            parts.append(str(raw["descriptionPlain"]))
        for item in raw.get("lists") or []:
            if isinstance(item, dict):
                text = str(item.get("text") or "")
                content = strip_html(item.get("content"))
                parts.append(f"{text}\n{content}".strip())
        if raw.get("additionalPlain"):
            parts.append(str(raw["additionalPlain"]))
        return "\n\n".join(p for p in parts if p) or None
    if ats == "ashby":
        if raw.get("descriptionPlain"):
            return str(raw["descriptionPlain"])
        if raw.get("descriptionHtml"):
            return strip_html(raw.get("descriptionHtml"))
    return None
