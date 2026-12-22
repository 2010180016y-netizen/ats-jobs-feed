"""Built-in Slack / generic webhook notifications for watch runs (optional).

One HTTPS POST per run, after the dataset rows are emitted:

* Slack incoming webhook (host ``hooks.slack.com``) → ``{"text": ...}``.
* Any other public HTTPS endpoint → structured JSON payload with ``event``,
  ``runSummary``, ``counts`` and the top changed jobs.

Safety guards (SSRF)
--------------------
* Only ``https`` URLs to public hosts are accepted. ``http``, ``file``, ``ftp``,
  localhost, ``*.local`` / ``*.internal`` / ``*.lan`` hostnames, embedded
  credentials, numeric-IP tricks and private / loopback / link-local / reserved
  IP literals are rejected *before* any network call.
* Redirects are not followed; 10 s timeout; no retries.
* A failed notification never fails the Actor run — it is recorded in
  ``RUN_SUMMARY.notification``.
* The webhook URL is a bearer secret: it is redacted (``…/[redacted]``) from
  every log line and from RUN_SUMMARY.
"""

from __future__ import annotations

import ipaddress
from typing import Any
from urllib.parse import urlsplit

import httpx

from . import config


class WebhookUrlError(ValueError):
    """Invalid or unsafe webhook URL (rejected before any network call)."""


_BLOCKED_HOST_SUFFIXES = (
    ".localhost",
    ".local",
    ".internal",
    ".home.arpa",
    ".lan",
    ".intranet",
)
_BLOCKED_HOSTS = {
    "localhost",
    "localhost.localdomain",
    "ip6-localhost",
    "metadata",
    "metadata.google.internal",
}


def validate_webhook_url(url: Any) -> str:
    """Return the cleaned URL or raise :class:`WebhookUrlError` (SSRF guard)."""
    text = str(url or "").strip()
    if not text:
        raise WebhookUrlError("webhookUrl is empty")
    if len(text) > 2048:
        raise WebhookUrlError("webhookUrl is too long")
    try:
        parts = urlsplit(text)
    except ValueError as exc:
        raise WebhookUrlError(f"webhookUrl is not a valid URL: {exc}") from exc
    scheme = parts.scheme.lower()
    if scheme != "https":
        raise WebhookUrlError(f"webhookUrl must use https (got scheme {scheme or 'none'!r})")
    if parts.username or parts.password:
        raise WebhookUrlError("webhookUrl must not contain embedded credentials")
    host = (parts.hostname or "").strip().lower().rstrip(".")
    if not host:
        raise WebhookUrlError("webhookUrl has no host")
    if host in _BLOCKED_HOSTS or host.endswith(_BLOCKED_HOST_SUFFIXES):
        raise WebhookUrlError(f"webhookUrl host {host!r} is a local/internal name (not allowed)")
    # IP literal (IPv4 / IPv6) — only globally routable addresses are allowed.
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None
    if ip is not None:
        if not ip.is_global or ip.is_multicast or ip.is_unspecified:
            raise WebhookUrlError(f"webhookUrl IP {host!r} is not a public address (not allowed)")
        return text
    # Numeric-only host such as 2130706433 or 0177.0.0.1 (integer IPv4 tricks).
    if host.replace(".", "").isdigit():
        raise WebhookUrlError(f"webhookUrl host {host!r} looks like a numeric IP address (not allowed)")
    if ":" in host:  # IPv6 literal that ipaddress could not parse
        raise WebhookUrlError(f"webhookUrl host {host!r} is not a valid address")
    return text


def redact_url(url: str) -> str:
    """Return ``https://host/[redacted]`` — the webhook path is a bearer secret."""
    try:
        parts = urlsplit(str(url or ""))
    except ValueError:
        return "[redacted]"
    host = parts.hostname or ""
    return f"{parts.scheme}://{host}/[redacted]" if host else "[redacted]"


def is_slack_webhook(url: str) -> bool:
    try:
        host = (urlsplit(url).hostname or "").lower()
    except ValueError:
        return False
    return host in config.NOTIFY_SLACK_HOSTS


def _job_brief(record: dict[str, Any]) -> dict[str, Any]:
    return {
        "recordId": record.get("recordId"),
        "changeType": record.get("changeType"),
        "title": record.get("title"),
        "company": record.get("company"),
        "ats": record.get("ats"),
        "location": record.get("location"),
        "url": record.get("url"),
        "postedAt": record.get("postedAt"),
        "experienceLevel": record.get("experienceLevel"),
        "salaryRaw": record.get("salaryRaw"),
        "changedFields": record.get("changedFields") or [],
        "closedAt": record.get("closedAt"),
    }


def build_payload(
    url: str,
    *,
    event: str,
    summary: dict[str, Any],
    changed_rows: list[dict[str, Any]],
) -> dict[str, Any]:
    """Build the Slack or generic JSON payload for one run."""
    counts = summary.get("counts") or {}
    top_rows = [_job_brief(r) for r in changed_rows[: config.NOTIFY_MAX_ROWS]]
    if is_slack_webhook(url):
        lines = [
            f":briefcase: *ATS Jobs Feed — {event}*",
            f"{counts.get('recordsEmitted', 0)} row(s) emitted · {counts.get('new', 0)} new · "
            f"{counts.get('updated', 0)} updated · {counts.get('closed', 0)} closed",
        ]
        for row in top_rows:
            title = row.get("title") or row.get("recordId")
            bits = [row.get("company") or ""]
            if row.get("changeType"):
                bits.append(str(row["changeType"]))
            if row.get("location"):
                bits.append(str(row["location"]))
            if row.get("changedFields"):
                bits.append("changed: " + ", ".join(row["changedFields"][:5]))
            lines.append(f"• {title} — {' · '.join(b for b in bits if b)}")
            if row.get("url"):
                lines.append(f"  {row['url']}")
        lines.append("_Source: Greenhouse · Lever · Ashby public job-board APIs._")
        return {"text": "\n".join(lines)}

    trimmed_summary = {
        "actor": summary.get("actor"),
        "actorVersion": summary.get("actorVersion"),
        "startedAt": summary.get("startedAt"),
        "finishedAt": summary.get("finishedAt"),
        "durationSeconds": summary.get("durationSeconds"),
        "mode": summary.get("mode"),
        "counts": counts,
        "boards": summary.get("boards"),
        "freeTierCapApplied": bool((summary.get("planLimits") or {}).get("freeTierCapApplied")),
        "errorCount": len(summary.get("errors") or []),
        "warningCount": len(summary.get("warnings") or []),
    }
    return {
        "event": event,
        "generatedAt": summary.get("finishedAt") or summary.get("startedAt"),
        "runSummary": trimmed_summary,
        "counts": {
            "new": counts.get("new", 0),
            "updated": counts.get("updated", 0),
            "closed": counts.get("closed", 0),
        },
        "jobs": top_rows,
    }


def post_webhook(
    url: str,
    payload: dict[str, Any],
    *,
    timeout_s: float | None = None,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """POST the payload once (no redirects). Never raises — returns a result dict."""
    result: dict[str, Any] = {"ok": False, "statusCode": None, "error": None}
    try:
        safe_url = validate_webhook_url(url)
    except WebhookUrlError as exc:
        result["error"] = str(exc)
        return result
    timeout = httpx.Timeout(config.NOTIFY_TIMEOUT_S if timeout_s is None else timeout_s)
    try:
        with httpx.Client(
            timeout=timeout,
            follow_redirects=False,
            transport=transport,
            headers={"User-Agent": config.USER_AGENT, "Accept": "application/json, */*"},
        ) as client:
            resp = client.post(safe_url, json=payload)
        result["statusCode"] = resp.status_code
        if 200 <= resp.status_code < 300:
            result["ok"] = True
        else:
            result["error"] = f"webhook answered HTTP {resp.status_code}"
    except Exception as exc:  # network error, timeout, etc. — never fail the run
        result["error"] = f"{type(exc).__name__}: {exc}"
    return result
