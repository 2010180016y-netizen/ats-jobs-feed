"""Salary extraction and normalisation across Greenhouse, Lever and Ashby.

Three structured sources are read first, then a text fallback:

* **Ashby** — ``job.compensation.summaryComponents`` / ``compensationTiers``
  (structured: currencyCode, interval, minValue, maxValue) and
  ``compensation.scrapeableCompensationSalarySummary`` (text, e.g. "€150K – €250K").
* **Lever** — ``posting.salaryRange`` (min, max, currency, interval).
* **Greenhouse** — ``pay_input_ranges`` when the board is fetched with
  ``pay_transparency=true`` (``min_cents``, ``max_cents``, ``currency_type``).
  The period (year vs hour) is inferred from the range size and the range title.
* **Text fallback** — amounts such as "$120,000 - $160,000", "$120K–$160K",
  "£90,000 to £110,000", "$50 - $65 per hour" in the description text.

Output fields (unified across ATS):

``salaryMin`` / ``salaryMax``   numbers in ``salaryPeriod`` units
``salaryCurrency``              ISO 4217 code (USD, EUR, GBP, CAD ...)
``salaryPeriod``                ``year`` | ``month`` | ``week`` | ``day`` | ``hour``
``salaryRaw``                   the source summary text (as published)
``salaryUsdMin`` / ``salaryUsdMax``  annualised USD estimate (rough static FX)
"""

from __future__ import annotations

import re
from typing import Any

from . import config

# --------------------------------------------------------------------------- #
# Currency handling
# --------------------------------------------------------------------------- #
_SYMBOL_TO_CODE = {
    "US$": "USD",
    "C$": "CAD",
    "CA$": "CAD",
    "A$": "AUD",
    "AU$": "AUD",
    "S$": "SGD",
    "HK$": "HKD",
    "NZ$": "NZD",
    "$": "USD",
    "€": "EUR",
    "£": "GBP",
    "¥": "JPY",
    "₹": "INR",
}
_CODE_TO_CURRENCY = {code: code for code in config.FX_TO_USD}
_CUR_TOKEN = (
    r"(?:US\$|C\$|CA\$|A\$|AU\$|S\$|HK\$|NZ\$|\$|€|£|¥|₹|"
    r"USD|EUR|GBP|CAD|AUD|NZD|SGD|CHF|SEK|NOK|DKK|PLN|INR|JPY|CNY|HKD|KRW|BRL|MXN|ZAR|ILS|AED|TRY)"
)
_AMOUNT = r"(?:\d{1,3}(?:[,\s]\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)"

_PERIOD_WORDS: list[tuple[str, re.Pattern[str]]] = [
    ("hour", re.compile(r"(?:per\s+hour|/\s*hr|/\s*hour|hourly|an\s+hour|per\s+hr\b|hourly\s+rate)", re.I)),
    ("day", re.compile(r"(?:per\s+day|/\s*day|daily|day\s+rate|per\s+diem)", re.I)),
    ("week", re.compile(r"(?:per\s+week|/\s*wk|/\s*week|weekly)", re.I)),
    ("month", re.compile(r"(?:per\s+month|/\s*mo\b|/\s*month|monthly|a\s+month)", re.I)),
    ("year", re.compile(r"(?:per\s+year|/\s*yr|/\s*year|per\s+annum|annually|annual(?:ly)?|yearly|a\s+year|base\s+pay|base\s+salary|salary\s+range|on[- ]target\s+earnings)", re.I)),
]

_SALARY_KEYWORD_RE = re.compile(
    r"(?:salary|compensation|pay\s+range|pay\s+scale|base\s+pay|total\s+compensation|remuneration|"
    r"hourly\s+rate|annual\s+salary|salary\s+range|wage|on[- ]target\s+earnings|\bote\b)",
    re.I,
)


def _parse_amount(raw: str, k_suffix: str | None = None) -> float | None:
    if not raw:
        return None
    s = raw.strip().replace(" ", "").replace(",", "")
    if not s:
        return None
    # European thousands separator: "80.000" / "1.250.000"
    if re.fullmatch(r"\d{1,3}(?:\.\d{3})+", s):
        s = s.replace(".", "")
    try:
        value = float(s)
    except ValueError:
        return None
    if k_suffix:
        value *= 1000.0
    return value


def _clean_number(value: float) -> int | float:
    if abs(value - round(value)) < 1e-6:
        return int(round(value))
    return round(value, 2)


def _period_from_interval(interval: Any) -> str | None:
    if not interval:
        return None
    text = str(interval).strip().lower()
    if "year" in text or "annual" in text:
        return "year"
    if "month" in text:
        return "month"
    if "week" in text:
        return "week"
    if "day" in text:
        return "day"
    if "hour" in text:
        return "hour"
    return None


def _infer_period_from_amount(max_amount: float, min_amount: float | None, hint_text: str = "") -> str:
    hint = (hint_text or "").lower()
    for period, pattern in _PERIOD_WORDS:
        if pattern.search(hint):
            return period
    top = max_amount if max_amount is not None else (min_amount or 0)
    if top <= 500:  # e.g. $25 - $40 / hour
        return "hour"
    if 500 < top <= 30000 and (min_amount or 0) >= 500:
        # a five-figure sum below typical annual salaries is most likely monthly
        return "month" if top < 15000 else "year"
    return "year"


def _annual_usd(amount: Any, currency: str | None, period: str | None) -> int | None:
    if amount is None or not currency or not period:
        return None
    fx = config.FX_TO_USD.get(str(currency).upper())
    multiplier = config.PERIODS_PER_YEAR.get(period)
    if fx is None or multiplier is None:
        return None
    try:
        return int(round(float(amount) * fx * multiplier))
    except (TypeError, ValueError):
        return None


def _empty_salary(source: str = "none") -> dict[str, Any]:
    return {
        "salaryMin": None,
        "salaryMax": None,
        "salaryCurrency": None,
        "salaryPeriod": None,
        "salaryRaw": None,
        "salaryUsdMin": None,
        "salaryUsdMax": None,
        "salarySource": source,
    }


def _build_salary(
    min_amount: float | None,
    max_amount: float | None,
    currency: str | None,
    period: str | None,
    raw: str | None,
    source: str,
) -> dict[str, Any] | None:
    """Validate + normalise one structured/text salary candidate."""
    if min_amount is None and max_amount is None:
        return None
    if min_amount is not None and min_amount < 0:
        min_amount = None
    if max_amount is not None and max_amount < 0:
        max_amount = None
    if min_amount is not None and max_amount is not None and max_amount < min_amount:
        min_amount, max_amount = max_amount, min_amount
    if period is None:
        period = _infer_period_from_amount(max_amount or min_amount or 0, min_amount, raw or "")
    if period not in config.PERIODS_PER_YEAR:
        period = "year"
    cur = (str(currency).strip().upper() if currency else None) or None
    cur = _SYMBOL_TO_CODE.get(str(currency).strip(), cur) if currency else None

    # Plausibility check in annualised USD (when the currency is known).
    top = max_amount if max_amount is not None else min_amount
    top_usd = _annual_usd(top, cur, period)
    if top_usd is not None and not (1500 <= top_usd <= 5_000_000):
        return None
    if top_usd is None and (cur is not None) and cur not in config.FX_TO_USD:
        # unknown currency: keep the raw figures, no USD estimate
        pass

    out = {
        "salaryMin": _clean_number(min_amount) if min_amount is not None else None,
        "salaryMax": _clean_number(max_amount) if max_amount is not None else None,
        "salaryCurrency": cur,
        "salaryPeriod": period,
        "salaryRaw": raw,
        "salaryUsdMin": _annual_usd(min_amount, cur, period) if min_amount is not None else None,
        "salaryUsdMax": _annual_usd(max_amount, cur, period) if max_amount is not None else None,
        "salarySource": source,
    }
    return out


# --------------------------------------------------------------------------- #
# Structured sources
# --------------------------------------------------------------------------- #
def from_ashby(comp: Any) -> dict[str, Any] | None:
    """Ashby ``job.compensation`` (requires ``includeCompensation=true``)."""
    if not isinstance(comp, dict):
        return None
    raw_summary = comp.get("scrapeableCompensationSalarySummary") or comp.get("compensationTierSummary")
    components: list[dict[str, Any]] = []
    for key in ("summaryComponents",):
        value = comp.get(key)
        if isinstance(value, list):
            components = [c for c in value if isinstance(c, dict)]
            if components:
                break
    if not components:
        tiers = comp.get("compensationTiers")
        if isinstance(tiers, list):
            for tier in tiers:
                if isinstance(tier, dict) and isinstance(tier.get("components"), list):
                    components = [c for c in tier["components"] if isinstance(c, dict)]
                    if components:
                        break

    for component in components:
        if str(component.get("compensationType") or "").lower() != "salary":
            continue
        min_v = component.get("minValue")
        max_v = component.get("maxValue")
        if min_v is None and max_v is None:
            continue
        currency = component.get("currencyCode")
        period = _period_from_interval(component.get("interval")) or _infer_period_from_amount(
            max_v or min_v or 0, min_v, str(raw_summary or "")
        )
        built = _build_salary(
            float(min_v) if min_v is not None else None,
            float(max_v) if max_v is not None else None,
            currency,
            period,
            raw_summary,
            "ashby_compensation",
        )
        if built:
            return built

    # Fall back to the published summary text ("€150K – €250K").
    if raw_summary:
        parsed = parse_salary_text(str(raw_summary))
        if parsed:
            parsed["salarySource"] = "ashby_summary_text"
            return parsed
    return None


def from_lever(salary_range: Any) -> dict[str, Any] | None:
    """Lever ``posting.salaryRange``."""
    if not isinstance(salary_range, dict):
        return None
    min_v = salary_range.get("min")
    max_v = salary_range.get("max")
    if min_v is None and max_v is None:
        return None
    period = _period_from_interval(salary_range.get("interval")) or _infer_period_from_amount(
        max_v or min_v or 0, min_v
    )
    currency = salary_range.get("currency")
    raw = f"{currency or ''} {min_v or ''} - {max_v or ''}".strip()
    return _build_salary(
        float(min_v) if min_v is not None else None,
        float(max_v) if max_v is not None else None,
        currency,
        period,
        raw,
        "lever_salary_range",
    )


def _fmt_amount(value: float | None) -> str:
    if value is None:
        return ""
    if abs(value - round(value)) < 1e-6:
        return f"{int(round(value)):,}"
    return f"{value:,.2f}"


def from_greenhouse(pay_input_ranges: Any) -> dict[str, Any] | None:
    """Greenhouse ``job.pay_input_ranges`` (``?pay_transparency=true``)."""
    if not isinstance(pay_input_ranges, list):
        return None
    for entry in pay_input_ranges:
        if not isinstance(entry, dict):
            continue
        min_cents = entry.get("min_cents")
        max_cents = entry.get("max_cents")
        if min_cents is None and max_cents is None:
            continue
        currency = entry.get("currency_type") or "USD"
        min_v = float(min_cents) / 100.0 if min_cents is not None else None
        max_v = float(max_cents) / 100.0 if max_cents is not None else None
        title = str(entry.get("title") or "").strip()
        period = _infer_period_from_amount(max_v or min_v or 0, min_v, title)
        raw_bits = [title] if title else []
        raw_bits.append(
            f"{(currency or '').strip()} {_fmt_amount(min_v)} - {_fmt_amount(max_v)}".strip()
        )
        built = _build_salary(min_v, max_v, currency, period, " · ".join(raw_bits), "greenhouse_pay_range")
        if built:
            return built
    return None


# --------------------------------------------------------------------------- #
# Text fallback
# --------------------------------------------------------------------------- #
_RANGE_PATTERNS = [
    # $120,000 - $160,000 | $120K–$160K | €80.000 - €100.000 | US$100K to US$130K
    re.compile(
        rf"(?P<cur>{_CUR_TOKEN})\s*(?P<lo>{_AMOUNT})\s*(?P<lok>[kK])?\s*(?:-|–|—|to|~)\s*(?P<cur2>{_CUR_TOKEN})?\s*(?P<hi>{_AMOUNT})\s*(?P<hik>[kK])?",
        re.I,
    ),
    # 120,000 - 160,000 USD | 120K–160K EUR
    re.compile(
        rf"(?P<lo>{_AMOUNT})\s*(?P<lok>[kK])?\s*(?:-|–|—|to)\s*(?P<hi>{_AMOUNT})\s*(?P<hik>[kK])?\s*(?P<cur>USD|EUR|GBP|CAD|AUD|SGD|CHF|INR|JPY|CNY|HKD|SEK|NOK|DKK|PLN|NZD|SGD|BRL|MXN|ZAR|ILS|AED|TRY)\b",
        re.I,
    ),
    # $120,000+ / $120K+
    re.compile(rf"(?P<cur>{_CUR_TOKEN})\s*(?P<lo>{_AMOUNT})\s*(?P<lok>[kK])?\s*\+", re.I),
    # $150,000 single (only with a salary keyword or period near)
    re.compile(rf"(?P<cur>{_CUR_TOKEN})\s*(?P<lo>{_AMOUNT})\s*(?P<lok>[kK])?\b", re.I),
]


_CURRENCY_HINT_RE = re.compile(
    r"[$€£¥₹]|\b(?:USD|EUR|GBP|CAD|AUD|NZD|SGD|CHF|SEK|NOK|DKK|PLN|INR|JPY|CNY|HKD|KRW|BRL|MXN|ZAR|ILS|AED|TRY)\b",
    re.I,
)


def parse_salary_text(text: str | None) -> dict[str, Any] | None:
    """Extract the most plausible salary range from free text (USD/EUR/GBP/CAD…)."""
    if not text or not isinstance(text, str):
        return None
    # Fast path: every salary pattern needs a currency symbol or code.
    if not _CURRENCY_HINT_RE.search(text):
        return None
    best: tuple[tuple[int, int, int, int], dict[str, Any]] | None = None
    for pattern_index, pattern in enumerate(_RANGE_PATTERNS):
        for match in pattern.finditer(text):
            s, e = match.span()
            groups = match.groupdict()
            cur_raw = groups.get("cur") or groups.get("cur2") or ""
            if isinstance(cur_raw, str) and cur_raw.upper() in _CODE_TO_CURRENCY:
                currency = cur_raw.upper()
            else:
                currency = _SYMBOL_TO_CODE.get(cur_raw.strip(), None)
            # "$" is USD unless the surrounding text says CAD/AUD/SGD/HKD/NZD
            window = text[max(0, s - 60): min(len(text), e + 60)]
            if currency == "USD":
                for marker, code in (("CAD", "CAD"), ("C$", "CAD"), ("AUD", "AUD"), ("A$", "AUD"), ("SGD", "SGD"), ("S$", "SGD"), ("HKD", "HKD"), ("HK$", "HKD"), ("NZD", "NZD"), ("NZ$", "NZD")):
                    if marker in window.upper():
                        currency = code
                        break

            lo = _parse_amount(groups.get("lo") or "", groups.get("lok"))
            hi = _parse_amount(groups.get("hi") or "", groups.get("hik"))
            if lo is None and hi is None:
                continue
            is_range = hi is not None
            if is_range and hi is not None and lo is not None and hi < lo:
                lo, hi = hi, lo

            period = None
            for p_name, p_re in _PERIOD_WORDS:
                if p_re.search(window):
                    period = p_name
                    break
            has_salary_word = bool(_SALARY_KEYWORD_RE.search(window))
            has_period_word = period is not None
            if not is_range and not has_period_word and not has_salary_word:
                continue  # a lone "$500" with no context is too noisy
            if period is None:
                period = _infer_period_from_amount(hi if hi is not None else lo, lo, window)

            raw = match.group(0).strip()
            built = _build_salary(lo, hi, currency, period, raw, "description_text")
            if not built:
                continue
            if not is_range and not has_period_word:
                # A lone amount without a period word ("$5 lunch stipend", "$500 referral
                # bonus") only counts when it plausibly reads as an annual salary.
                annual_top = built.get("salaryUsdMax") or built.get("salaryUsdMin") or 0
                if annual_top < 20000:
                    continue
            score = (
                1 if is_range else 0,
                1 if has_salary_word else 0,
                1 if has_period_word else 0,
                -pattern_index,
            )
            if best is None or score > best[0]:
                best = (score, built)
    return best[1] if best else None


# --------------------------------------------------------------------------- #
# Unified entry point
# --------------------------------------------------------------------------- #
def extract_compensation(ats: str, raw_job: dict[str, Any], description_text: str | None = None) -> dict[str, Any]:
    """Return the unified salary fields for one raw job payload."""
    structured: dict[str, Any] | None = None
    if ats == "ashby":
        structured = from_ashby(raw_job.get("compensation"))
    elif ats == "lever":
        structured = from_lever(raw_job.get("salaryRange"))
    elif ats == "greenhouse":
        structured = from_greenhouse(raw_job.get("pay_input_ranges"))
    if structured:
        return structured

    if description_text:
        parsed = parse_salary_text(description_text)
        if parsed:
            return parsed
    return _empty_salary("none")
