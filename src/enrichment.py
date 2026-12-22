"""Enrichment fields that turn a raw posting into a decision-ready row.

Adds to every normalised record:

* ``visaSponsorship`` — ``sponsored`` | ``no_sponsorship`` | ``us_citizen_only`` | ``unknown``
  extracted from the posting text (negations first, so "we do not sponsor visas" is never
  read as sponsored).
* ``roleCategory`` — one of 11 functional families (``engineering``, ``data_ml``, ``product``,
  ``design``, ``sales_gtm``, ``marketing``, ``operations``, ``finance_legal``,
  ``hr_recruiting``, ``support``, ``other``) from the title, falling back to department/team.
* ``skills`` — canonical tech/stack tags found in the title + description with word-boundary
  regexes (``python``, ``typescript``, ``react``, ``go``, ``rust``, ``sql``, ``aws``, ``gcp``,
  ``kubernetes``, ``llm``, ``pytorch``, ``terraform``, ``snowflake`` ...).
* ``postedAgeDays`` / ``isFresh`` — age of the posting in whole days and a 7-day freshness flag.
* ``boardUrl`` — the company's own public careers board URL on its ATS.

All extractors are deterministic, dependency-free and conservative: when the text does not
state something, the field stays ``unknown`` / ``other`` / ``None`` rather than guessing.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

from . import config

# --------------------------------------------------------------------------- #
# Board URL
# --------------------------------------------------------------------------- #
_TOKEN_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,80}$")
_BOARD_URL_TEMPLATES = {
    "greenhouse": "https://boards.greenhouse.io/{token}",
    "lever": "https://jobs.lever.co/{token}",
    "ashby": "https://jobs.ashbyhq.com/{token}",
}


def board_url(ats: str, token: str | None) -> str | None:
    """Public careers-board URL for a board (e.g. https://boards.greenhouse.io/stripe)."""
    template = _BOARD_URL_TEMPLATES.get(str(ats or "").strip().lower())
    tok = str(token or "").strip()
    if not template or not _TOKEN_RE.match(tok):
        return None
    return template.format(token=tok)


# --------------------------------------------------------------------------- #
# Visa sponsorship
# --------------------------------------------------------------------------- #
_CITIZEN_RE = re.compile(
    r"(?:"
    r"\bmust\s+be\s+(?:a\s+|an\s+)?(?:u\.?s\.?|united\s+states)\s+citizen\b"
    r"|\bu\.?s\.?\s+citizenship\s+(?:is\s+)?(?:required|mandatory)\b"
    r"|\bcitizenship\s+(?:is\s+)?required\b"
    r"|\b(?:u\.?s\.?|united\s+states)\s+citizen(?:s)?\s+(?:only|required)\b"
    r"|\bonly\s+(?:u\.?s\.?|united\s+states)\s+citizens\b"
    r"|\bmust\s+(?:hold|have|possess)\s+(?:a\s+|active\s+)?(?:u\.?s\.?|united\s+states)\s+citizenship\b"
    r"|\bsecurity\s+clearance\b[^.\n]{0,30}\b(?:is\s+)?(?:required|needed|mandatory)\b"
    r"|\bmust\s+(?:have|hold|possess|be\s+able\s+to\s+obtain)\b[^.\n]{0,30}\bsecurity\s+clearance\b"
    r")",
    re.I,
)

_NEGATION_BEFORE = (
    r"\b(?:no|not|never|cannot|can['’]t|can\s+not|unable(?:\s+to)?|won['’]t|will\s+not|"
    r"does\s+not|doesn['’]t|do\s+not|don['’]t|isn['’]t|is\s+not|aren['’]t|are\s+not|"
    r"without|not\s+able(?:\s+to)?|not\s+in\s+a\s+position\s+to|not\s+offer(?:ed|ing)?)\b"
)

_NEGATIVE_RE = re.compile(
    rf"(?:{_NEGATION_BEFORE}[^.\n]{{0,55}}\bsponsor(?:ship|ships|ing|ed|s)?\b)"
    r"|(?:\bsponsorship\b[^.\n]{0,45}\b(?:is\s+not\s+(?:available|offered|provided)|"
    r"not\s+available|not\s+offered|not\s+provided|unavailable|isn['’]t\s+available)\b)"
    r"|(?:\bno\s+(?:visa\s+|h-?1b\s+|employment\s+|work\s+)?sponsorship\b)"
    r"|(?:\bwithout\s+(?:visa\s+|employer\s+|company\s+|work\s+)?sponsorship\b)"
    r"|(?:\b(?:candidates?|applicants?)\s+(?:who\s+)?(?:requir\w+|need\w+)\s+sponsorship\b"
    r"[^.\n]{0,40}\b(?:not\s+be\s+(?:considered|eligible|accepted)|cannot\s+be\s+considered|will\s+not\s+be)\b)",
    re.I,
)

_POSITIVE_RE = re.compile(
    r"(?:\b(?:we|we['’]ll|company|employer|team)\s+"
    r"(?:do|does|will|can|are\s+able\s+to|happy\s+to|able\s+to|willing\s+to|gladly|"
    r"offer(?:s|ing)?|provide(?:s|ing)?|support(?:s|ing)?)?\s*"
    r"(?:visa\s+|h-?1b\s+|employment\s+|work\s+)?sponsor(?:ship|ing|s)?\b)"
    r"|(?:(?:do|does|will|can|are\s+able\s+to|happy\s+to|able\s+to|willing\s+to|open\s+to|"
    r"offer(?:s|ing)?|provide(?:s|ing)?|support(?:s|ing)?)\s+"
    r"(?:visa\s+|h-?1b\s+|employment\s+|work\s+)?sponsor(?:ship|ing|s)?\b)"
    r"|(?:\bsponsor(?:s|ing)?\s+(?:visas?|h-?1b|work\s+visas?|employment\s+visas?|green\s+cards?)\b)"
    r"|(?:\b(?:visa|h-?1b|work\s+visa|employment\s+visa)\s+sponsorship\s*[:\-–]?\s*(?:is\s+)?"
    r"(?:available|offered|provided|supported|yes)\b)"
    r"|(?:\bsponsorship\s*[:\-–]?\s*(?:is\s+)?(?:available|offered|provided|supported|yes)\b)"
    r"|(?:\bvisa\s+(?:support|assistance)\b)"
    r"|(?:\b(?:open\s+to|welcomes?|accepts?|considers?)\b[^.\n]{0,45}\bsponsorship\b)"
    r"|(?:\bopen\s+to\s+(?:visa\s+)?sponsor(?:ship|ing)\b)",
    re.I,
)

_VISA_PRECHECK = ("sponsor", "citizen", "clearance", "visa support", "visa assistance")

# A positive "we sponsor …" only counts when the sentence is about immigration —
# "we will sponsor you for relocation" or event sponsorships are not visa sponsorship.
_VISA_CUE_RE = re.compile(
    r"\b(?:visa|visas|h-?1b|work\s+(?:authorization|permit|visa)|immigration|green\s+card|"
    r"employment\s+authorization|tn\s+status|opt)\b",
    re.I,
)
_VISA_SCAN_LIMIT = 60_000  # cap the scanned text (large postings)


def extract_visa_sponsorship(text: str | None) -> str:
    """Classify what a posting says about visa sponsorship.

    Returns ``us_citizen_only`` | ``no_sponsorship`` | ``sponsored`` | ``unknown``.
    Negations are checked before positives. Conservative: "must be authorised to work"
    alone stays ``unknown`` (it does not state a sponsorship policy).
    """
    if not text or not isinstance(text, str):
        return "unknown"
    sample = text[:_VISA_SCAN_LIMIT]
    lower = sample.lower()
    if not any(token in lower for token in _VISA_PRECHECK):
        return "unknown"

    if _CITIZEN_RE.search(sample):
        return "us_citizen_only"
    if _NEGATIVE_RE.search(sample):
        return "no_sponsorship"
    for match in _POSITIVE_RE.finditer(sample):
        before = sample[max(0, match.start() - 45): match.start()].lower()
        if re.search(_NEGATION_BEFORE, before):
            continue  # "we do not offer visa sponsorship" etc.
        context = sample[max(0, match.start() - 50): min(len(sample), match.end() + 60)]
        if not _VISA_CUE_RE.search(context):
            continue  # "we will sponsor your relocation" / event sponsorships
        return "sponsored"
    return "unknown"


# --------------------------------------------------------------------------- #
# Role category
# --------------------------------------------------------------------------- #
_ROLE_RULES: list[tuple[str, re.Pattern[str]]] = [
    (
        "sales_gtm",
        re.compile(
            r"\b(?:sales|salesforce|account\s+executive|account\s+manager|business\s+development|"
            r"bdr|sdr|partnerships?|go[- ]to[- ]market|gtm|revenue\s+operations|revops|"
            r"solutions?\s+(?:engineer|architect|consultant)|sales\s+engineer|commercial)\b",
            re.I,
        ),
    ),
    (
        "data_ml",
        re.compile(
            r"\b(?:data\s+(?:scientist|science|engineer|engineering|analyst|analytics|architect|platform)|"
            r"machine\s+learning|ml\s+(?:engineer|scientist|ops|platform)|"
            r"ai\s+(?:engineer|researcher|scientist|trainer)|applied\s+scientist|research\s+scientist|"
            r"deep\s+learning|computer\s+vision|\bnlp\b|\bllm\b|analytics\s+engineer|"
            r"business\s+intelligence|bi\s+(?:developer|analyst)|statistician|quantitative)\b",
            re.I,
        ),
    ),
    (
        "design",
        re.compile(
            r"\b(?:designer|design\s+(?:lead|manager|director|system|systems|ops|operations)|"
            r"user\s+experience|user\s+interface|\bux\b|\bui\b|interaction\s+design|visual\s+design|"
            r"brand\s+design|product\s+design|graphic|illustrator|motion\s+design)\b",
            re.I,
        ),
    ),
    (
        "product",
        re.compile(
            r"\b(?:product\s+(?:manager|management|owner|lead|director|analyst|strategist|planner)|"
            r"group\s+product\s+manager|chief\s+product\s+officer|\bcpo\b|technical\s+program\s+manager)\b",
            re.I,
        ),
    ),
    (
        "hr_recruiting",
        re.compile(
            r"\b(?:recruiter|recruiting|recruitment|talent\s+(?:acquisition|partner|sourcer|manager|lead)|"
            r"human\s+resources|\bhr\b|people\s+(?:ops|operations|partner|manager|team|experience)|"
            r"hris|total\s+rewards|compensation\s+and\s+benefits|learning\s+and\s+development)\b",
            re.I,
        ),
    ),
    (
        "finance_legal",
        re.compile(
            r"\b(?:finance|financial|accountant|accounting|tax|controller|treasury|audit|fp&a|"
            r"legal|counsel|attorney|paralegal|compliance|contracts?\s+manager|payroll|investment|"
            r"equity\s+analyst|procurement\s+analyst)\b",
            re.I,
        ),
    ),
    (
        "marketing",
        re.compile(
            r"\b(?:marketing|growth|seo|content|brand|communications|public\s+relations|social\s+media|"
            r"demand\s+gen(?:eration)?|product\s+marketing|copywriter|community\s+manager|"
            r"events?\s+(?:manager|marketing))\b",
            re.I,
        ),
    ),
    (
        "support",
        re.compile(
            r"\b(?:customer\s+success|customer\s+support|customer\s+service|technical\s+support|"
            r"support\s+(?:engineer|specialist|agent|manager|lead)|help\s+desk|helpdesk|"
            r"success\s+manager|support\s+representative|renewals?|customer\s+experience|"
            r"community\s+support|trust\s+and\s+safety)\b",
            re.I,
        ),
    ),
    (
        "operations",
        re.compile(
            r"\b(?:operations|\bops\b|supply\s+chain|logistics|program\s+manager|project\s+manager|"
            r"chief\s+of\s+staff|business\s+analyst|strategy|strategic|"
            r"quality\s+(?:assurance|control|engineer|manager)|facilities|procurement|warehouse|"
            r"manufacturing|production\s+(?:manager|supervisor|operator)|office\s+manager|"
            r"(?:office|operations|administrative|facilities)\s+coordinator|"
            r"executive\s+assistant|administrative|implementation|delivery\s+manager|"
            r"site\s+reliability\s+manager)\b",
            re.I,
        ),
    ),
    (
        "engineering",
        re.compile(
            r"\b(?:engineer|engineering|developer|software|programmer|\bsre\b|devops|architect|"
            r"\bqa\b|q\.?a\.?\s*engineer|test\s+engineer|automation\s+engineer|infrastructure|platform|"
            r"frontend|front[- ]end|backend|back[- ]end|full[- ]stack|fullstack|\bweb\b|mobile|ios|"
            r"android|embedded|firmware|cloud|security|data\s+center|technical\s+lead|tech\s+lead|"
            r"it\s+support|system\s+administrator|sysadmin|network\s+engineer)\b",
            re.I,
        ),
    ),
]


def _match_role(text: str) -> str | None:
    if not text:
        return None
    for category, pattern in _ROLE_RULES:
        if pattern.search(text):
            return category
    return None


def classify_role(title: str | None, department: str | None = None, team: str | None = None) -> str:
    """Map a posting to one functional family (``config.ROLE_CATEGORIES``)."""
    category = _match_role(str(title or ""))
    if category:
        return category
    fallback = " ".join(part for part in (str(department or ""), str(team or "")) if part)
    category = _match_role(fallback)
    return category or "other"


# --------------------------------------------------------------------------- #
# Skills / stack tags
# --------------------------------------------------------------------------- #
# Canonical order = output order. Each entry: (tag, regex fragment).
_SKILL_DEFS: list[tuple[str, str]] = [
    ("python", r"(?<![A-Za-z0-9])python3?(?![A-Za-z0-9])"),
    ("typescript", r"(?<![A-Za-z0-9])typescript(?![A-Za-z0-9])"),
    ("javascript", r"(?<![A-Za-z0-9])javascript(?![A-Za-z0-9])"),
    ("react", r"(?<![A-Za-z0-9])react(?:\.?js)?(?![A-Za-z0-9])"),
    ("nextjs", r"(?<![A-Za-z0-9])next\.?js(?![A-Za-z0-9])"),
    ("nodejs", r"(?<![A-Za-z0-9])node\.?js(?![A-Za-z0-9])"),
    ("go", r"(?<![A-Za-z0-9])(?:golang|(?-i:Go)(?!\s+(?:to|live|ahead|beyond|back|forward|out|through|above|over|up|down|on|in|into|from|for|with|the|a|an|get|big|slow|fast|far)\b))(?![A-Za-z0-9])"),
    ("rust", r"(?<![A-Za-z0-9])rust(?![A-Za-z0-9])"),
    ("java", r"(?<![A-Za-z0-9])java(?![A-Za-z0-9])"),
    ("kotlin", r"(?<![A-Za-z0-9])kotlin(?![A-Za-z0-9])"),
    ("swift", r"(?<![A-Za-z0-9])swift(?:ui)?(?![A-Za-z0-9])"),
    ("ruby", r"(?<![A-Za-z0-9])ruby(?![A-Za-z0-9])"),
    ("php", r"(?<![A-Za-z0-9])php(?![A-Za-z0-9])"),
    ("scala", r"(?<![A-Za-z0-9])scala(?![A-Za-z0-9])"),
    ("cpp", r"(?<![A-Za-z0-9])c\+\+(?![A-Za-z0-9])"),
    ("csharp", r"(?<![A-Za-z0-9])c#(?![A-Za-z0-9])"),
    ("sql", r"(?<![A-Za-z0-9])sql(?![A-Za-z0-9])"),
    ("postgres", r"(?<![A-Za-z0-9])postgres(?:ql)?(?![A-Za-z0-9])"),
    ("mysql", r"(?<![A-Za-z0-9])mysql(?![A-Za-z0-9])"),
    ("mongodb", r"(?<![A-Za-z0-9])mongo(?:db)?(?![A-Za-z0-9])"),
    ("redis", r"(?<![A-Za-z0-9])redis(?![A-Za-z0-9])"),
    ("kafka", r"(?<![A-Za-z0-9])kafka(?![A-Za-z0-9])"),
    ("spark", r"(?<![A-Za-z0-9])(?:spark|pyspark)(?![A-Za-z0-9])"),
    ("airflow", r"(?<![A-Za-z0-9])airflow(?![A-Za-z0-9])"),
    ("dbt", r"(?<![A-Za-z0-9])dbt(?![A-Za-z0-9])"),
    ("snowflake", r"(?<![A-Za-z0-9])snowflake(?![A-Za-z0-9])"),
    ("bigquery", r"(?<![A-Za-z0-9])bigquery(?![A-Za-z0-9])"),
    ("databricks", r"(?<![A-Za-z0-9])databricks(?![A-Za-z0-9])"),
    ("aws", r"(?<![A-Za-z0-9])(?:aws|amazon\s+web\s+services)(?![A-Za-z0-9])"),
    ("gcp", r"(?<![A-Za-z0-9])(?:gcp|google\s+cloud)(?![A-Za-z0-9])"),
    ("azure", r"(?<![A-Za-z0-9])azure(?![A-Za-z0-9])"),
    ("kubernetes", r"(?<![A-Za-z0-9])(?:kubernetes|k8s)(?![A-Za-z0-9])"),
    ("docker", r"(?<![A-Za-z0-9])docker(?![A-Za-z0-9])"),
    ("terraform", r"(?<![A-Za-z0-9])terraform(?![A-Za-z0-9])"),
    ("linux", r"(?<![A-Za-z0-9])linux(?![A-Za-z0-9])"),
    ("llm", r"(?<![A-Za-z0-9])(?:llms?|generative\s+ai|genai)(?![A-Za-z0-9])"),
    ("pytorch", r"(?<![A-Za-z0-9])pytorch(?![A-Za-z0-9])"),
    ("tensorflow", r"(?<![A-Za-z0-9])tensorflow(?![A-Za-z0-9])"),
    ("salesforce", r"(?<![A-Za-z0-9])salesforce(?![A-Za-z0-9])"),
    ("figma", r"(?<![A-Za-z0-9])figma(?![A-Za-z0-9])"),
]

_SKILL_TAG_BY_FRAGMENT = [(tag, frag) for tag, frag in _SKILL_DEFS]
_SKILL_MATCH_TO_TAG: dict[str, str] = {}
for _tag, _frag in _SKILL_DEFS:
    _SKILL_MATCH_TO_TAG[_frag] = _tag
_SKILL_PATTERN = re.compile(
    "|".join(f"(?P<s{idx}>{frag})" for idx, (_tag, frag) in enumerate(_SKILL_DEFS)),
    re.I,
)
_MAX_SKILLS = 20
_SKILL_SCAN_LIMIT = 40_000


def extract_skills(title: str | None, text: str | None = None) -> list[str]:
    """Canonical stack tags found in the title + description (word-boundary, deterministic)."""
    parts = [str(title or "")]
    if text:
        parts.append(str(text)[:_SKILL_SCAN_LIMIT])
    blob = "\n".join(p for p in parts if p)
    if not blob:
        return []
    found: set[int] = set()
    for match in _SKILL_PATTERN.finditer(blob):
        name = match.lastgroup or ""
        if name.startswith("s") and name[1:].isdigit():
            found.add(int(name[1:]))
        if len(found) >= _MAX_SKILLS:
            break
    return [_SKILL_DEFS[idx][0] for idx in sorted(found)][:_MAX_SKILLS]


# --------------------------------------------------------------------------- #
# Posting age
# --------------------------------------------------------------------------- #
def parse_iso(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def posted_age_days(posted_at: Any, now: datetime | None = None) -> int | None:
    """Whole days between the posting date and ``now`` (0 for a posting from today)."""
    dt = parse_iso(posted_at)
    if dt is None:
        return None
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    seconds = (now - dt).total_seconds()
    if seconds < 0:
        return 0
    return int(seconds // 86400)


def is_fresh(age_days: int | None, window_days: int = config.FRESH_WINDOW_DAYS) -> bool:
    return age_days is not None and age_days <= window_days
