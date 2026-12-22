"""Experience-level and years-of-experience extraction.

The best-known complaint about the #1 competitor in this niche is that it has
*no entry-level (0-1 year) filter*. This module turns free-text job postings
into comparable fields:

``experienceLevel``
    ``intern`` | ``entry`` | ``mid`` | ``senior`` | ``lead`` | ``executive`` | ``unspecified``
``minYearsRequired`` / ``maxYearsRequired``
    integer years when the posting states them (e.g. ``0-1 years`` → 0 / 1,
    ``5+ years`` → 5 / None), else ``None``.

Design goals
------------
* High precision on explicit requirement phrasing: "3-5 years of experience",
  "0-1 years", "minimum 5 years", "5+ years", "new grad", "no experience
  required", "entry level".
* Low false positives on company-history text: "we've been in business for
  25 years", "founded in 2012", "over the past 10 years".
* Deterministic and dependency-free (regex only).
"""

from __future__ import annotations

import re
from typing import Any

EXPERIENCE_LEVELS = ("intern", "entry", "mid", "senior", "lead", "executive", "unspecified")

# --------------------------------------------------------------------------- #
# Number words → int
# --------------------------------------------------------------------------- #
_WORD_NUMBERS = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12,
}

_NUM = r"(?:\d{1,2}|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)"
_YEAR = r"(?:years?|yrs?)"

# --------------------------------------------------------------------------- #
# Requirement patterns, most explicit first.
# --------------------------------------------------------------------------- #
def _years_range(min_part: str, max_part: str) -> str:
    return rf"(?P<{min_part}>{_NUM})\s*(?:-|–|—|to)\s*(?P<{max_part}>{_NUM})"


_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    # "0-1 years", "3–5 years", "4 to 6 years"
    ("range", re.compile(rf"{_years_range('min', 'max')}\s*\+?\s*{_YEAR}\b", re.I)),
    # "5+ years", "3+ yrs"
    ("plus", re.compile(rf"(?P<min>{_NUM})\s*\+\s*{_YEAR}\b", re.I)),
    # "5 years of experience", "3 yrs relevant experience"
    (
        "years_of_experience",
        re.compile(
            rf"(?P<min>{_NUM})\s*{_YEAR}\s+(?:of\s+)?(?:relevant\s+|related\s+|professional\s+|full[- ]time\s+"
            rf"|industry\s+|hands[- ]on\s+|work\s+|working\s+|prior\s+|directly\s+related\s+)?experience\b",
            re.I,
        ),
    ),
    # "minimum 5 years", "at least 3 years", "requires 2 years"
    (
        "minimum",
        re.compile(
            rf"(?:minimum(?:\s+of)?|min\.?|at least|requires?|required|need(?:ed)?)\s+(?:of\s+)?(?P<min>{_NUM})\s*\+?\s*{_YEAR}\b",
            re.I,
        ),
    ),
    # "Experience: 3+ years"
    ("experience_colon", re.compile(rf"experience\s*[:\-]\s*(?P<min>{_NUM})\s*\+?\s*{_YEAR}\b", re.I)),
    # loose: any "N years" — accepted only when "experience" is nearby
    ("loose", re.compile(rf"(?P<min>{_NUM})\s*\+?\s*{_YEAR}\b", re.I)),
]

# Company-history context that must NOT be read as a candidate requirement.
_HISTORY_RE = re.compile(
    r"(?:we(?:'ve|\s+have)?\s+been|we(?:'ve|\s+have)?\s+worked|we\s+operate|our\s+(?:team|company|firm|agency|business|clients)|"
    r"the\s+company|has\s+been|have\s+been|founded|established|in\s+business|operating\s+for|"
    r"over\s+the\s+(?:past|last)|for\s+over|for\s+more\s+than|the\s+(?:past|last)\s+\w+\s+years|since\s+\d{4})",
    re.I,
)

_NO_EXPERIENCE_RE = re.compile(
    r"\b(?:no\s+(?:prior\s+|previous\s+|professional\s+)?(?:work\s+)?experience\s+(?:is\s+)?(?:required|necessary|needed)|"
    r"experience\s+(?:is\s+)?not\s+(?:required|necessary)|no\s+experience\s+required)\b",
    re.I,
)

# --------------------------------------------------------------------------- #
# Title signals
# --------------------------------------------------------------------------- #
_INTERN_RE = re.compile(r"\b(?:intern|interns|internship|internships|co-?op)\b", re.I)
_EXEC_RE = re.compile(
    r"\b(?:chief\b|c[cefimort]o\b|chro\b|vp\b|svp\b|evp\b|vice\s+president|head\s+of|director)\b", re.I
)
_LEAD_RE = re.compile(
    r"\b(?:principal|distinguished|tech\s+lead|team\s+lead|lead\b|leader\b|architect|manager|supervisor)\b"
    r"|\bstaff\s+(?:software|engineer|scientist|designer|product|data|security|technical|devops|platform|machine|research|developer)",
    re.I,
)
_SENIOR_RE = re.compile(r"\bsenior\b|\bsr\.?(?=[\s,)-]|$)|\bsnr\.?(?=[\s,)-]|$)", re.I)
_ENTRY_TITLE_RE = re.compile(
    r"\b(?:junior|jr\.?(?=[\s,)-]|$)|entry[-\s]level|new\s+grad(?:uate)?|recent\s+graduate|early[-\s]career|graduate\s+(?:engineer|developer|program|programme|analyst))\b",
    re.I,
)

# Entry-level wording inside the description (lower priority than explicit years).
_ENTRY_TEXT_RE = re.compile(
    r"\b(?:entry[-\s]level|new\s+grad(?:uate)?|recent\s+graduate|early[-\s]career|no\s+prior\s+experience|no\s+experience\s+required)\b",
    re.I,
)
_NOT_ENTRY_RE = re.compile(r"\b(?:not|no\s+longer|isn't|is\s+not)\s+(?:an?\s+)?(?:entry[-\s]level|for\s+new\s+grad)", re.I)


def _to_int(token: str) -> int | None:
    t = token.strip().lower()
    if t.isdigit():
        return int(t)
    return _WORD_NUMBERS.get(t)


def _context_around(text: str, start: int, end: int, *, before: int = 70, after: int = 40) -> str:
    return text[max(0, start - before): min(len(text), end + after)]


def _is_history_context(text: str, start: int, end: int) -> bool:
    before = text[max(0, start - 70): start]
    if _HISTORY_RE.search(before):
        return True
    # "over 5 years", "past 10 years" directly in front of the number → history
    # (note: "looking for 8+ years" is a requirement, so "for" is NOT in this list)
    if re.search(r"\b(?:over|past|last|next)\s+$", before[-14:], re.I):
        return True
    return False


def _find_year_requirements(text: str) -> tuple[int | None, int | None, list[str]]:
    """Extract (minYearsRequired, maxYearsRequired, signals) from free text."""
    if not text:
        return None, None, []
    # Fast path: every pattern needs the word year/years/yr/yrs.
    lowered = text.lower()
    if "year" not in lowered and "yr" not in lowered:
        return None, None, []
    accepted: list[tuple[int, int, int, int, str, str]] = []  # (priority, start, min, max, kind, raw)
    occupied: list[tuple[int, int]] = []

    for priority, (kind, pattern) in enumerate(_PATTERNS):
        for m in pattern.finditer(text):
            s, e = m.span()
            if any(not (e <= a or s >= b) for a, b in occupied):
                continue  # overlaps an already accepted match
            groups = m.groupdict()
            min_v = _to_int(groups.get("min") or "")
            max_v = _to_int(groups["max"]) if groups.get("max") else None
            if min_v is None:
                continue
            if max_v is not None and max_v < min_v:
                min_v, max_v = max_v, min_v
            if min_v > 30 or (max_v is not None and max_v > 30):
                continue
            if _is_history_context(text, s, e):
                continue
            if kind == "loose":
                # loose "N years" only counts when "experience" is close by
                window = text[max(0, s - 40): min(len(text), e + 45)].lower()
                if "experience" not in window and "exp " not in window:
                    continue
            if kind == "years_of_experience" or kind == "minimum":
                pass
            accepted.append((priority, s, min_v, max_v, kind, m.group(0).strip()))
            occupied.append((s, e))

    if not accepted:
        return None, None, []

    accepted.sort(key=lambda x: (x[0], x[1]))
    _, _, min_v, max_v, kind, raw = accepted[0]
    signals = [raw]
    return min_v, max_v, signals


def _level_from_years(min_y: int | None, max_y: int | None) -> str | None:
    if min_y is None and max_y is None:
        return None
    if max_y is not None and max_y <= 2:
        return "entry"
    if min_y is not None and min_y >= 8:
        return "lead"
    if min_y is not None and min_y >= 5:
        return "senior"
    if min_y is not None and min_y >= 2:
        return "mid"
    if max_y is not None and max_y <= 4:
        return "mid"
    if min_y is not None and min_y <= 1:
        return "entry"
    return None


def _classify(title: str, description: str, min_y: int | None, max_y: int | None) -> tuple[str, str]:
    """Return (experienceLevel, signal)."""
    if title:
        if _INTERN_RE.search(title):
            return "intern", "title:intern"
        if _EXEC_RE.search(title):
            return "executive", "title:executive"
        if _LEAD_RE.search(title):
            return "lead", "title:lead"
        if _SENIOR_RE.search(title):
            return "senior", "title:senior"
        if _ENTRY_TITLE_RE.search(title):
            return "entry", "title:entry"

    level = _level_from_years(min_y, max_y)
    if level:
        return level, f"years:{min_y}-{max_y}"

    if description:
        if _NO_EXPERIENCE_RE.search(description):
            return "entry", "text:no-experience-required"
        for m in _ENTRY_TEXT_RE.finditer(description):
            before = description[max(0, m.start() - 30): m.start()]
            if _NOT_ENTRY_RE.search(before + m.group(0)):
                continue
            return "entry", "text:entry-level"
    return "unspecified", "none"


def extract_experience(title: str | None, description: str | None = None) -> dict[str, Any]:
    """Classify one posting's experience level and explicit year requirements.

    Returns a dict with ``experienceLevel``, ``minYearsRequired``,
    ``maxYearsRequired`` and ``experienceSignals`` (short debug strings).
    """
    title = (title or "").strip()
    description = description or ""

    # Year requirements: the title is checked first (a rare but authoritative
    # place), then the description.
    min_y, max_y, signals = _find_year_requirements(title)
    if min_y is None and max_y is None:
        min_y, max_y, signals = _find_year_requirements(description)

    level, signal = _classify(title, description, min_y, max_y)
    return {
        "experienceLevel": level,
        "minYearsRequired": min_y,
        "maxYearsRequired": max_y,
        "experienceSignals": signals + ([signal] if signal != "none" else []),
    }
