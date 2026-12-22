import httpx
import pytest

from src import config
from src.clients import (
    AtsHttpClient,
    HostRateLimiter,
    InvalidTokenError,
    board_url,
    fetch_boards,
    validate_token,
)


def make_client(handler, **kwargs):
    return AtsHttpClient(
        transport=httpx.MockTransport(handler),
        min_intervals={"greenhouse": 0, "lever": 0, "ashby": 0},
        **kwargs,
    )


# --------------------------------------------------------------------------- #
# URL + token
# --------------------------------------------------------------------------- #
def test_board_urls():
    assert board_url("greenhouse", "stripe") == (
        "https://boards-api.greenhouse.io/v1/boards/stripe/jobs?pay_transparency=true"
    )
    assert board_url("greenhouse", "stripe", include_content=True) == (
        "https://boards-api.greenhouse.io/v1/boards/stripe/jobs?pay_transparency=true&content=true"
    )
    assert board_url("lever", "spotify") == "https://api.lever.co/v0/postings/spotify?mode=json"
    assert board_url("ashby", "openai") == (
        "https://api.ashbyhq.com/posting-api/job-board/openai?includeCompensation=true"
    )


@pytest.mark.parametrize("token", ["stripe", "andurilindustries", "Linear", "mistral.ai", "a-b_c"])
def test_validate_token_accepts(token):
    assert validate_token(token) == token


@pytest.mark.parametrize("token", ["", "../etc", "a/b", "tok?x=1", "tok en", "x" * 90, "tok#frag"])
def test_validate_token_rejects(token):
    with pytest.raises(InvalidTokenError):
        validate_token(token)


# --------------------------------------------------------------------------- #
# fetch_board
# --------------------------------------------------------------------------- #
GH_PAYLOAD = {"jobs": [{"id": 1, "title": "Engineer", "absolute_url": "https://x/1", "location": {"name": "Remote"}}]}
LEVER_PAYLOAD = [{"id": "abc", "text": "Engineer", "hostedUrl": "https://jobs.lever.co/x/abc"}]
ASHBY_PAYLOAD = {"jobs": [{"id": "j1", "title": "Engineer", "jobUrl": "https://jobs.ashbyhq.com/x/j1"}]}


def test_fetch_board_greenhouse():
    seen = []

    def handler(request):
        seen.append(str(request.url))
        assert request.headers["User-Agent"] == config.USER_AGENT
        return httpx.Response(200, json=GH_PAYLOAD)

    client = make_client(handler)
    result = client.fetch_board("greenhouse", "stripe")
    assert result.ok is True and len(result.jobs) == 1
    assert result.attempts == 1
    assert seen[0].endswith("/v1/boards/stripe/jobs?pay_transparency=true")


def test_fetch_board_lever_and_ashby():
    def handler(request):
        if "lever.co" in str(request.url):
            return httpx.Response(200, json=LEVER_PAYLOAD)
        return httpx.Response(200, json=ASHBY_PAYLOAD)

    client = make_client(handler)
    lever = client.fetch_board("lever", "spotify")
    ashby = client.fetch_board("ashby", "openai")
    assert lever.ok and lever.jobs[0]["id"] == "abc"
    assert ashby.ok and ashby.jobs[0]["id"] == "j1"


def test_fetch_board_404_fails_fast():
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(404, json={"error": "not found"})

    client = make_client(handler)
    result = client.fetch_board("greenhouse", "nope")
    assert result.ok is False
    assert result.status_code == 404
    assert "404" in result.error
    assert len(calls) == 1  # no retry for 4xx
    assert result.attempts == 1


def test_fetch_board_retries_429_then_succeeds(monkeypatch):
    monkeypatch.setattr("src.clients.time.sleep", lambda _s: None)
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(429, headers={"Retry-After": "1"}, json={"error": "rate limited"})
        return httpx.Response(200, json=GH_PAYLOAD)

    client = make_client(handler, max_retries=2)
    result = client.fetch_board("greenhouse", "stripe")
    assert result.ok is True
    assert result.attempts == 2
    assert calls["n"] == 2


def test_fetch_board_retries_exhausted(monkeypatch):
    monkeypatch.setattr("src.clients.time.sleep", lambda _s: None)

    def handler(request):
        return httpx.Response(503, text="down")

    client = make_client(handler, max_retries=2)
    result = client.fetch_board("ashby", "openai")
    assert result.ok is False
    assert result.attempts == 3
    assert "503" in result.error


def test_fetch_board_unexpected_shape():
    client = make_client(lambda request: httpx.Response(200, json=["unexpected"]))
    result = client.fetch_board("greenhouse", "stripe")
    assert result.ok is False and "unexpected payload shape" in result.error


def test_fetch_board_invalid_token_never_calls_network():
    def handler(request):  # pragma: no cover
        raise AssertionError("no network call expected")

    client = make_client(handler)
    result = client.fetch_board("greenhouse", "../bad")
    assert result.ok is False and "invalid board token" in result.error


def test_fetch_board_invalid_json():
    client = make_client(lambda request: httpx.Response(200, text="<html>not json</html>"))
    result = client.fetch_board("lever", "spotify")
    assert result.ok is False and "invalid JSON" in result.error


def test_fetch_boards_runs_all_ats():
    def handler(request):
        url = str(request.url)
        if "greenhouse" in url:
            return httpx.Response(200, json=GH_PAYLOAD)
        if "lever" in url:
            if "bad" in url:
                return httpx.Response(404, json={})
            return httpx.Response(200, json=LEVER_PAYLOAD)
        return httpx.Response(200, json=ASHBY_PAYLOAD)

    client = make_client(handler)
    boards = [
        {"ats": "greenhouse", "token": "stripe"},
        {"ats": "lever", "token": "spotify"},
        {"ats": "lever", "token": "bad"},
        {"ats": "ashby", "token": "openai"},
    ]
    results = fetch_boards(client, boards, include_description=False)
    by_key = {f"{r.ats}:{r.token}": r for r in results}
    assert by_key["greenhouse:stripe"].ok
    assert by_key["lever:spotify"].ok
    assert by_key["lever:bad"].ok is False
    assert by_key["ashby:openai"].ok


def test_rate_limiter_spacing():
    import time as _time

    limiter = HostRateLimiter(0.05)
    start = _time.monotonic()
    for _ in range(3):
        limiter.wait()
    elapsed = _time.monotonic() - start
    assert elapsed >= 0.09  # two gaps of 0.05s (first slot immediate)
