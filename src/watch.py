"""Watch-mode snapshot diffing: NEW / UPDATED / CLOSED detection.

A snapshot of every matched job is kept in the Apify Key-Value Store (key
``snapshotKey``). On the next run:

* a job that was not in the snapshot → ``NEW`` (``changeType: "NEW"``)
* a job whose watchable fields changed → ``UPDATED`` + ``changedFields``
* a job that was in the snapshot but is no longer on its board →
  ``CLOSED`` + ``closedAt`` (only when that board was fetched successfully in
  this run, so a network hiccup never mass-closes jobs)
* everything else → ``UNCHANGED`` (counted, not emitted)

``firstRunMode``: ``emitAll`` (first run emits every matched job as NEW) or
``baseline`` (first run only stores the snapshot — 0 rows, $0 in event charges).

The snapshot also stores a ``filterSignature`` (filters + scanned boards). If
the filters or the scanned board set change between runs, missing jobs are
*not* reported as CLOSED; the snapshot simply resets to the new selection.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone
from typing import Any

from . import config
from .enrichment import board_url

# Identity fields carried into CLOSED rows so a closed job is still readable.
_IDENTITY_FIELDS = ("id", "ats", "boardToken", "company", "title", "url", "boardUrl")


def snapshot_fields(record: dict[str, Any]) -> dict[str, Any]:
    """The subset of a row that defines its watchable state."""
    return {field: record.get(field) for field in config.WATCH_FIELDS}


def fingerprint(fields: dict[str, Any]) -> str:
    canonical = json.dumps(fields, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha1(canonical.encode("utf-8")).hexdigest()[:16]


def filter_signature(filters: dict[str, Any], board_keys: list[str] | None = None) -> str:
    """Stable hash of the filters + scanned board set (for CLOSED safety)."""
    payload = {"filters": filters, "boards": sorted(board_keys or [])}
    canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha1(canonical.encode("utf-8")).hexdigest()[:16]


def empty_state() -> dict[str, Any]:
    return {"version": config.STATE_VERSION, "updatedAt": None, "filterSignature": None, "records": {}}


def _iso(now: datetime) -> str:
    return now.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _parse_iso(value: Any) -> datetime | None:
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (ValueError, TypeError):
        return None


def diff_and_update(
    records: list[dict[str, Any]],
    state: dict[str, Any] | None,
    *,
    board_outcomes: dict[str, bool] | None = None,
    scanned_boards: set[str] | None = None,
    filter_sig: str | None = None,
    now: datetime | None = None,
    retention_days: int = config.SNAPSHOT_RETENTION_DAYS,
    max_records: int = config.MAX_STATE_RECORDS,
) -> tuple[list[dict[str, Any]], dict[str, Any], dict[str, int]]:
    """Annotate current records with changeType/changedFields and return the new state.

    Parameters
    ----------
    records:
        Normalised records matched in this run (already filtered).
    state:
        Previous snapshot from the Key-Value Store (or ``None`` on the first run).
    board_outcomes:
        ``{"ats:token": True/False}`` — whether each board was fetched OK this run.
        A board missing from this mapping is never treated as "closed".
    scanned_boards:
        Set of ``"ats:token"`` boards included in this run.
    filter_sig:
        Signature of filters + scanned boards (see :func:`filter_signature`).

    Returns
    -------
    ``(events, new_state, counts)`` where ``events`` holds the rows to emit
    (NEW, UPDATED and CLOSED) and ``counts`` has
    ``new / updated / unchanged / closed``.
    """
    now = now or datetime.now(timezone.utc)
    now_iso = _iso(now)
    state = dict(state or empty_state())
    prev_records: dict[str, Any] = dict(state.get("records") or {})
    merged: dict[str, Any] = dict(prev_records)

    # Is the previous snapshot comparable for "missing = closed" detection?
    prev_sig = state.get("filterSignature")
    comparable = prev_sig is None or filter_sig is None or prev_sig == filter_sig

    counts = {"new": 0, "updated": 0, "unchanged": 0, "closed": 0}
    events: list[dict[str, Any]] = []
    seen: set[str] = set()

    for record in records:
        key = record.get("recordId")
        if not key:
            continue
        seen.add(key)
        fields = snapshot_fields(record)
        fp = fingerprint(fields)
        prev = prev_records.get(key)
        if prev is None:
            change_type, changed_fields = "NEW", []
            first_seen = now_iso
        elif prev.get("fingerprint") != fp:
            change_type = "UPDATED"
            prev_fields = prev.get("fields") or {}
            changed_fields = [f for f in config.WATCH_FIELDS if prev_fields.get(f) != fields.get(f)]
            first_seen = prev.get("firstSeenAt") or now_iso
        else:
            change_type, changed_fields = "UNCHANGED", []
            first_seen = prev.get("firstSeenAt") or now_iso

        record["changeType"] = change_type
        record["changedFields"] = changed_fields
        record["firstSeen"] = first_seen
        record["lastSeen"] = now_iso

        board_key = f"{record.get('ats')}:{record.get('boardToken')}"
        merged[key] = {
            "fingerprint": fp,
            "fields": fields,
            "identity": {f: record.get(f) for f in _IDENTITY_FIELDS},
            "board": board_key,
            "firstSeenAt": first_seen,
            "lastSeenAt": now_iso,
        }

        if change_type == "UNCHANGED":
            counts["unchanged"] += 1
        else:
            counts[change_type.lower()] += 1
            events.append(record)

    # ---- CLOSED: in the previous snapshot, absent from this run ------------
    if comparable and prev_records and board_outcomes is not None and scanned_boards is not None:
        for key, prev in prev_records.items():
            if key in seen:
                continue
            board_key = prev.get("board")
            if board_key not in scanned_boards:
                continue  # board not scanned this run (e.g. maxBoards) → leave as-is
            if board_outcomes.get(board_key) is not True:
                continue  # board fetch failed → never close its jobs
            closed = _closed_record(key, prev, now_iso)
            events.append(closed)
            counts["closed"] += 1
            merged.pop(key, None)  # drop from the active snapshot

    if not comparable:
        # Filters or board selection changed → reset the snapshot to this run's
        # matches (keeps firstSeenAt for jobs that are still matched).
        merged = {k: v for k, v in merged.items() if k in seen}

    # ---- prune stale entries / enforce cap ---------------------------------
    cutoff = now - timedelta(days=retention_days)

    def _fresh(entry: dict[str, Any]) -> bool:
        last = _parse_iso(entry.get("lastSeenAt"))
        return last is not None and last >= cutoff

    merged = {k: v for k, v in merged.items() if _fresh(v)}
    if len(merged) > max_records:
        ordered = sorted(merged.items(), key=lambda kv: str(kv[1].get("lastSeenAt") or ""), reverse=True)
        merged = dict(ordered[:max_records])

    new_state = {
        "version": config.STATE_VERSION,
        "updatedAt": now_iso,
        "filterSignature": filter_sig if filter_sig is not None else prev_sig,
        "records": merged,
    }
    return events, new_state, counts


def _closed_record(record_id: str, prev: dict[str, Any], now_iso: str) -> dict[str, Any]:
    identity = prev.get("identity") or {}
    fields = prev.get("fields") or {}
    record: dict[str, Any] = {"recordId": record_id, **identity}
    record.update(fields)
    record["changeType"] = "CLOSED"
    record["changedFields"] = []
    record["firstSeen"] = prev.get("firstSeenAt")
    record["lastSeen"] = prev.get("lastSeenAt")
    record["closedAt"] = now_iso
    record["isActive"] = False
    record["dataSource"] = f"{identity.get('ats')}_public_api"
    record["rawMetadata"] = {}
    record["scrapedAt"] = now_iso
    if not record.get("boardUrl"):
        record["boardUrl"] = board_url(identity.get("ats") or "", identity.get("boardToken"))
    # v1.1.0 fields that are not watch fields keep a well-formed default on CLOSED rows
    record.setdefault("skills", [])
    record.setdefault("postedAgeDays", None)
    record.setdefault("isFresh", False)
    if record.get("roleCategory") is None:
        record["roleCategory"] = "other"
    if record.get("visaSponsorship") is None:
        record["visaSponsorship"] = "unknown"
    return record
