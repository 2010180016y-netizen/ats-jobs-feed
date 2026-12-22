"""Pay-per-event routing and the free-plan cap.

Pricing (see ``.actor/pricing.json``):

========================  ===========  ==========================================
event                     price        charged when
========================  ===========  ==========================================
``job-record`` (primary)  $0.003/row   every search row and every NEW watch row
                          ($3 / 1K)    (incl. first-run ``emitAll`` rows)
``job-changed``           $0.001/row   a watch row whose ``changeType`` is
                          ($1 / 1K)    ``UPDATED`` (a watchable field changed)
``job-closed``            $0.001/row   a watch row whose ``changeType`` is
                          ($1 / 1K)    ``CLOSED`` (job removed from the board)
========================  ===========  ==========================================

The ``$3/1K`` entry price is a quarter of the $12/1K the #1 competitor charges,
and delta rows (UPDATED / CLOSED) cost $1/1K. A ``baseline`` first run emits 0
rows → $0 in event charges.

Free-plan cap
-------------
Apify does not pay developers for runs started by users on the free plan
(``APIFY_IS_AT_HOME=1`` and ``APIFY_USER_IS_PAYING != 1``). Such runs are
hard-capped to ``freeTierMaxResults`` rows (default 20) so a free run is a
preview, not a bulk export.
"""

from __future__ import annotations

from typing import Any, Iterable

from . import config


def charge_event_for(record: dict[str, Any]) -> str:
    """Return the Apify pay-per-event name that applies to one emitted row."""
    change = str(record.get("changeType") or "").upper()
    if change == "UPDATED":
        return config.EVENT_CHANGED
    if change == "CLOSED":
        return config.EVENT_CLOSED
    return config.EVENT_RECORD


def count_charge_events(records: Iterable[dict[str, Any]]) -> dict[str, int]:
    """Count rows per chargeable event (for RUN_SUMMARY and tests)."""
    counts: dict[str, int] = {}
    for record in records:
        event = charge_event_for(record)
        counts[event] = counts.get(event, 0) + 1
    return counts


def resolve_free_tier_max_results(value: Any) -> int:
    """Clamp the user-supplied free-plan cap to 1..MAX_FREE_TIER_CAP."""
    try:
        number = int(value)
    except (TypeError, ValueError):
        number = config.DEFAULT_FREE_TIER_MAX_RESULTS
    return max(1, min(number, config.MAX_FREE_TIER_CAP))


def apply_plan_cap(
    requested_max_results: int,
    free_tier_max_results: Any,
    plan: dict[str, Any],
) -> dict[str, Any]:
    """Return the effective ``maxResults`` cap for this run.

    Free-plan runs (``plan["isFreeTier"]``) are capped to
    ``freeTierMaxResults`` (default 20, hard ceiling 200). Paid and local runs
    keep the requested ``maxResults``.
    """
    requested = max(0, int(requested_max_results))
    cap = resolve_free_tier_max_results(free_tier_max_results)
    if plan.get("isFreeTier"):
        return {
            "tier": plan.get("tier"),
            "requestedMaxResults": requested,
            "maxResults": min(requested, cap),
            "freeTierCapApplied": True,
            "freeTierMaxResults": cap,
            "reason": f"free-plan run is capped to {cap} rows (set freeTierMaxResults to raise, max {config.MAX_FREE_TIER_CAP})",
        }
    return {
        "tier": plan.get("tier"),
        "requestedMaxResults": requested,
        "maxResults": requested,
        "freeTierCapApplied": False,
        "freeTierMaxResults": cap,
        "reason": None,
    }
