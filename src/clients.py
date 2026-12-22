"""HTTP clients for the three official, keyless public ATS job-board APIs.

Only these three sources are ever called:

* **Greenhouse** — ``GET https://boards-api.greenhouse.io/v1/boards/{token}/jobs``
  (``?content=true`` adds descriptions, ``?pay_transparency=true`` adds pay ranges)
* **Lever** — ``GET https://api.lever.co/v0/postings/{token}?mode=json``
  (robots.txt ``Crawl-delay: 1`` → >= 1.05 s between Lever requests)
* **Ashby** — ``GET https://api.ashbyhq.com/posting-api/job-board/{token}?includeCompensation=true``

Design
------
* Thread-safe ``httpx.Client`` shared by worker threads.
* One host-level minimum interval per ATS (``HostRateLimiter``) so a pool of
  workers still never exceeds the polite rate.
* Retries with exponential backoff on 429 / 5xx / network errors; ``Retry-After``
  honoured; 4xx (other than 429) fails fast.
* ``fetch_board`` never raises: a failed board is returned as a result with
  ``ok=False`` and an ``error`` string so one bad board cannot kill a run.

No proxies, no browser, no login, no cookies — the APIs are public by design.
"""

from __future__ import annotations

import queue
import re
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Iterable
from urllib.parse import quote

import httpx

from . import config
from .normalize import strip_html  # re-exported: HTML tag cleaning helper for API payloads

_TOKEN_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,80}$")


class InvalidTokenError(ValueError):
    """Board token failed validation (prevents URL/path injection)."""


def validate_token(token: Any) -> str:
    text = str(token or "").strip()
    if not _TOKEN_RE.match(text):
        raise InvalidTokenError(f"invalid board token: {token!r}")
    return text


class HostRateLimiter:
    """One global minimum interval per host, shared across worker threads."""

    def __init__(self, min_interval_s: float) -> None:
        self._min_interval = max(0.0, float(min_interval_s))
        self._lock = threading.Lock()
        self._next_slot = 0.0

    def wait(self) -> None:
        if self._min_interval <= 0:
            return
        with self._lock:
            now = time.monotonic()
            slot = max(now, self._next_slot)
            self._next_slot = slot + self._min_interval
        delay = slot - time.monotonic()
        if delay > 0:
            time.sleep(delay)


@dataclass
class BoardFetchResult:
    """Outcome of fetching one board listing."""

    ats: str
    token: str
    ok: bool
    jobs: list[dict[str, Any]] = field(default_factory=list)
    error: str | None = None
    status_code: int | None = None
    attempts: int = 0
    elapsed_ms: int = 0

    def to_summary(self) -> dict[str, Any]:
        return {
            "ats": self.ats,
            "token": self.token,
            "ok": self.ok,
            "jobCount": len(self.jobs) if self.ok else 0,
            "error": self.error,
            "statusCode": self.status_code,
            "elapsedMs": self.elapsed_ms,
        }


def board_url(ats: str, token: str, *, include_content: bool = False) -> str:
    """Build the public listing URL for a board token."""
    tok = quote(validate_token(token), safe="")
    if ats == "greenhouse":
        params = "pay_transparency=true" + ("&content=true" if include_content else "")
        return f"{config.GREENHOUSE_BOARD_URL.format(token=tok)}?{params}"
    if ats == "lever":
        return config.LEVER_POSTINGS_URL.format(token=tok)
    if ats == "ashby":
        return f"{config.ASHBY_BOARD_URL.format(token=tok)}?includeCompensation=true"
    raise ValueError(f"unsupported ats: {ats!r}")


class AtsHttpClient:
    """Thread-safe client with polite rate limiting and retries."""

    def __init__(
        self,
        *,
        min_intervals: dict[str, float] | None = None,
        timeout_s: float | None = None,
        max_retries: int | None = None,
        transport: httpx.BaseTransport | None = None,
        user_agent: str | None = None,
    ) -> None:
        intervals = {
            "greenhouse": config.GREENHOUSE_MIN_INTERVAL_S,
            "lever": config.LEVER_MIN_INTERVAL_S,
            "ashby": config.ASHBY_MIN_INTERVAL_S,
        }
        if min_intervals:
            intervals.update(min_intervals)
        self._limiters = {ats: HostRateLimiter(seconds) for ats, seconds in intervals.items()}
        self._max_retries = config.MAX_RETRIES if max_retries is None else max_retries
        self._timeout = config.REQUEST_TIMEOUT_S if timeout_s is None else timeout_s
        self._client = httpx.Client(
            timeout=httpx.Timeout(self._timeout, connect=config.CONNECT_TIMEOUT_S),
            headers={
                "User-Agent": user_agent or config.USER_AGENT,
                "Accept": "application/json",
            },
            follow_redirects=False,
            transport=transport,
            limits=httpx.Limits(max_connections=12, max_keepalive_connections=8),
        )

    # Context manager support ------------------------------------------------
    def __enter__(self) -> "AtsHttpClient":
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()

    def close(self) -> None:
        self._client.close()

    # Low level --------------------------------------------------------------
    def _get_json(self, ats: str, url: str) -> tuple[int | None, Any, str | None, int]:
        """GET with retry/backoff. Returns (status, json, error, attempts)."""
        attempts = 0
        status: int | None = None
        last_error: str | None = None
        limiter = self._limiters.get(ats)
        for attempt in range(self._max_retries + 1):
            attempts += 1
            if limiter:
                limiter.wait()
            try:
                resp = self._client.get(url)
                status = resp.status_code
                if status == 200:
                    try:
                        return status, resp.json(), None, attempts
                    except ValueError as exc:
                        return status, None, f"invalid JSON payload: {exc}", attempts
                if status not in (429,) and 400 <= status < 500:
                    return status, None, f"HTTP {status}", attempts
                last_error = f"HTTP {status}"
                delay = config.RETRY_BACKOFF_S * (2 ** attempt)
                retry_after = resp.headers.get("Retry-After")
                if retry_after:
                    try:
                        delay = max(delay, min(config.MAX_RETRY_AFTER_S, float(retry_after)))
                    except ValueError:
                        pass
                if attempt < self._max_retries:
                    time.sleep(delay)
            except httpx.HTTPError as exc:
                last_error = f"{type(exc).__name__}: {exc}"
                if attempt < self._max_retries:
                    time.sleep(config.RETRY_BACKOFF_S * (2 ** attempt))
        return status, None, last_error or "request failed", attempts

    # Board listing ----------------------------------------------------------
    def fetch_board(self, ats: str, token: str, *, include_content: bool = False) -> BoardFetchResult:
        """Fetch one board's public job listing. Never raises."""
        started = time.monotonic()
        try:
            url = board_url(ats, token, include_content=include_content and ats == "greenhouse")
        except (InvalidTokenError, ValueError) as exc:
            return BoardFetchResult(ats=ats, token=str(token), ok=False, error=str(exc))

        status, data, error, attempts = self._get_json(ats, url)
        elapsed = int((time.monotonic() - started) * 1000)
        if error is not None:
            return BoardFetchResult(
                ats=ats, token=token, ok=False, error=error, status_code=status, attempts=attempts, elapsed_ms=elapsed
            )

        if ats == "greenhouse":
            if not isinstance(data, dict) or not isinstance(data.get("jobs"), list):
                return BoardFetchResult(
                    ats=ats, token=token, ok=False, error="unexpected payload shape",
                    status_code=status, attempts=attempts, elapsed_ms=elapsed,
                )
            jobs = data["jobs"]
        elif ats == "lever":
            if not isinstance(data, list):
                return BoardFetchResult(
                    ats=ats, token=token, ok=False, error="unexpected payload shape (expected array)",
                    status_code=status, attempts=attempts, elapsed_ms=elapsed,
                )
            jobs = data
        elif ats == "ashby":
            if not isinstance(data, dict) or not isinstance(data.get("jobs"), list):
                return BoardFetchResult(
                    ats=ats, token=token, ok=False, error="unexpected payload shape",
                    status_code=status, attempts=attempts, elapsed_ms=elapsed,
                )
            jobs = data["jobs"]
        else:
            return BoardFetchResult(ats=ats, token=token, ok=False, error=f"unsupported ats: {ats}")

        jobs = [j for j in jobs if isinstance(j, dict)]
        return BoardFetchResult(
            ats=ats, token=token, ok=True, jobs=jobs, status_code=status, attempts=attempts, elapsed_ms=elapsed
        )


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def fetch_boards(
    client: AtsHttpClient,
    boards: Iterable[dict[str, Any]],
    *,
    include_description: bool = False,
    greenhouse_workers: int | None = None,
    on_result: Callable[[BoardFetchResult], bool] | None = None,
) -> list[BoardFetchResult]:
    """Fetch many boards concurrently — one worker group per ATS.

    Each group is bounded by its own worker count and the shared host rate limiter:

    * Greenhouse: 4 workers (1 when descriptions are requested — the payload
      can be dozens of MB on very large boards).
    * Ashby: 2 workers (payloads always include full descriptions).
    * Lever: 1 worker (robots.txt Crawl-delay: 1).

    ``on_result(result)`` is called from the calling thread as each board finishes
    (in completion order). Returning ``True`` stops the scan early: no further
    boards are started and the remaining in-flight requests are abandoned (the
    worker threads are daemons, so the run does not wait for slow stragglers).
    Without ``on_result`` every board is fetched and returned.
    """
    grouped: dict[str, list[dict[str, Any]]] = {"greenhouse": [], "lever": [], "ashby": []}
    for board in boards:
        ats = board.get("ats")
        if ats in grouped:
            grouped[ats].append(board)
    total = sum(len(items) for items in grouped.values())
    if total == 0:
        return []

    if greenhouse_workers is None:
        greenhouse_workers = 1 if include_description else config.GREENHOUSE_WORKERS
    workers_by_ats = {
        "greenhouse": greenhouse_workers,
        "ashby": config.ASHBY_WORKERS,
        "lever": config.LEVER_WORKERS,
    }

    out_queue: "queue.Queue[BoardFetchResult]" = queue.Queue()
    stop_event = threading.Event()

    def worker(ats: str, in_queue: "queue.Queue[dict[str, Any]]") -> None:
        while not stop_event.is_set():
            try:
                item = in_queue.get_nowait()
            except queue.Empty:
                return
            try:
                result = client.fetch_board(ats, item["token"], include_content=include_description)
            except Exception:  # client closed / aborted during an early stop — ignore
                if stop_event.is_set():
                    return
                result = BoardFetchResult(ats=ats, token=str(item.get("token")), ok=False, error="fetch raised")
            out_queue.put(result)

    threads: list[threading.Thread] = []
    for ats, items in grouped.items():
        if not items:
            continue
        in_queue: "queue.Queue[dict[str, Any]]" = queue.Queue()
        for item in items:
            in_queue.put(item)
        for _ in range(max(1, workers_by_ats[ats])):
            thread = threading.Thread(target=worker, args=(ats, in_queue), daemon=True, name=f"ats-fetch-{ats}")
            thread.start()
            threads.append(thread)

    results: list[BoardFetchResult] = []
    stopped = False
    while len(results) < total:
        try:
            result = out_queue.get(timeout=0.5)
        except queue.Empty:
            if stopped or not any(t.is_alive() for t in threads):
                break
            continue
        results.append(result)
        if on_result is not None and not stopped:
            try:
                if on_result(result):
                    stopped = True
                    stop_event.set()
                    break
            except Exception:  # a callback error must not kill the fetch loop
                pass
    return results
