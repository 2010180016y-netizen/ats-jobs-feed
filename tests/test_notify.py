import json

import httpx
import pytest

from src.notify import (
    WebhookUrlError,
    build_payload,
    is_slack_webhook,
    post_webhook,
    redact_url,
    validate_webhook_url,
)


# --------------------------------------------------------------------------- #
# SSRF guard
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "url",
    [
        "https://hooks.slack.com/services/T000/B000/XXXX",
        "https://example.com/webhook",
        "https://8.8.8.8/hook",
        "https://webhook.site/abc-123",
    ],
)
def test_validate_webhook_url_accepts_public_https(url):
    assert validate_webhook_url(url) == url


@pytest.mark.parametrize(
    "url",
    [
        "",
        "http://example.com/hook",
        "ftp://example.com/hook",
        "file:///etc/passwd",
        "https://localhost/hook",
        "https://localhost.localdomain/hook",
        "https://foo.local/hook",
        "https://service.internal/hook",
        "https://intranet.lan/hook",
        "https://metadata.google.internal/computeMetadata/v1",
        "https://127.0.0.1/hook",
        "https://10.0.0.5/hook",
        "https://192.168.1.10/hook",
        "https://169.254.169.254/latest/meta-data",
        "https://[::1]/hook",
        "https://2130706433/hook",
        "https://user:pass@example.com/hook",
        "not a url",
    ],
)
def test_validate_webhook_url_rejects_unsafe(url):
    with pytest.raises(WebhookUrlError):
        validate_webhook_url(url)


def test_redact_url_hides_path():
    assert redact_url("https://hooks.slack.com/services/T000/B000/secret") == "https://hooks.slack.com/[redacted]"
    assert redact_url("") == "[redacted]"


def test_is_slack_webhook():
    assert is_slack_webhook("https://hooks.slack.com/services/T/B/X") is True
    assert is_slack_webhook("https://example.com/hook") is False


# --------------------------------------------------------------------------- #
# Payloads
# --------------------------------------------------------------------------- #
SUMMARY = {
    "actor": "ats-jobs-feed",
    "actorVersion": "1.0.0",
    "startedAt": "2026-12-23T01:00:00Z",
    "finishedAt": "2026-12-23T01:01:00Z",
    "durationSeconds": 60,
    "mode": "watch",
    "counts": {"recordsEmitted": 2, "new": 1, "updated": 1, "closed": 0},
    "boards": {"requested": 10, "fetchedOk": 10, "failed": 0},
    "planLimits": {"freeTierCapApplied": False},
    "errors": [],
    "warnings": [],
}
ROWS = [
    {"recordId": "greenhouse:acme:1", "changeType": "NEW", "title": "Software Engineer", "company": "Acme", "ats": "greenhouse",
     "location": "Remote - US", "url": "https://boards.greenhouse.io/acme/jobs/1", "changedFields": []},
    {"recordId": "greenhouse:acme:2", "changeType": "UPDATED", "title": "Data Engineer", "company": "Acme", "ats": "greenhouse",
     "location": "NYC", "url": "https://boards.greenhouse.io/acme/jobs/2", "changedFields": ["salaryMax", "title"]},
]


def test_slack_payload_has_text_block():
    payload = build_payload("https://hooks.slack.com/services/T/B/X", event="watch run", summary=SUMMARY, changed_rows=ROWS)
    assert "text" in payload
    assert "Software Engineer" in payload["text"]
    assert "salaryMax" in payload["text"]


def test_generic_payload_is_structured_json():
    payload = build_payload("https://example.com/hook", event="watch run", summary=SUMMARY, changed_rows=ROWS)
    assert payload["event"] == "watch run"
    assert payload["counts"] == {"new": 1, "updated": 1, "closed": 0}
    assert len(payload["jobs"]) == 2
    assert payload["runSummary"]["mode"] == "watch"
    json.dumps(payload)  # must be serialisable


def test_payload_limits_rows():
    rows = [dict(ROWS[0], recordId=f"x:{i}") for i in range(50)]
    payload = build_payload("https://example.com/hook", event="watch run", summary=SUMMARY, changed_rows=rows)
    assert len(payload["jobs"]) == 10  # NOTIFY_MAX_ROWS


# --------------------------------------------------------------------------- #
# POST
# --------------------------------------------------------------------------- #
def test_post_webhook_success():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((str(request.url), json.loads(request.content)))
        return httpx.Response(200, json={"ok": True})

    result = post_webhook("https://example.com/hook", {"a": 1}, transport=httpx.MockTransport(handler))
    assert result["ok"] is True and result["statusCode"] == 200
    assert calls == [("https://example.com/hook", {"a": 1})]


def test_post_webhook_failure_is_returned_not_raised():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="boom")

    result = post_webhook("https://example.com/hook", {}, transport=httpx.MockTransport(handler))
    assert result["ok"] is False and result["statusCode"] == 500
    assert "500" in result["error"]


def test_post_webhook_rejects_unsafe_url_before_network():
    def handler(request: httpx.Request) -> httpx.Response:  # pragma: no cover - must not be called
        raise AssertionError("network call should not happen")

    result = post_webhook("http://127.0.0.1/hook", {}, transport=httpx.MockTransport(handler))
    assert result["ok"] is False and result["error"]
