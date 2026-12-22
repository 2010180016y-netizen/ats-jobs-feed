"""Apify Actor entry point for ATS Jobs Feed (Greenhouse · Lever · Ashby)."""

from __future__ import annotations

import asyncio
from typing import Any

from apify import Actor

from . import config
from .billing import charge_event_for
from .pipeline import AtsJobsPipeline, InputError, resolve_input


async def main() -> None:
    await Actor.init()
    try:
        raw_input: dict[str, Any] = await Actor.get_input() or {}
        try:
            inp = resolve_input(raw_input)
        except InputError as exc:
            Actor.log.error(f"Invalid input: {exc}")
            await Actor.exit(exit_code=1, status_message=f"Invalid input: {exc}")
            return

        spending_limit_reached = False
        charge_events: dict[str, int] = {}

        async def push_record(record: dict[str, Any]) -> None:
            nonlocal spending_limit_reached
            if spending_limit_reached:
                return
            # Pay-per-event routing (see .actor/pricing.json):
            #   UPDATED watch rows → job-changed ($0.001)
            #   CLOSED watch rows  → job-closed  ($0.001)
            #   everything else    → job-record  ($0.003: search rows, NEW rows)
            event_name = charge_event_for(record)
            result = await Actor.push_data(record, charged_event_name=event_name)
            charge_events[event_name] = charge_events.get(event_name, 0) + 1
            if getattr(result, "event_charge_limit_reached", False):
                spending_limit_reached = True
                Actor.log.warning("Pay-per-event spending limit reached — stopping emissions.")

        async def kv_get(key: str) -> Any:
            return await Actor.get_value(key)

        async def kv_set(key: str, value: Any) -> None:
            await Actor.set_value(key, value)

        pipeline = AtsJobsPipeline(
            inp,
            push_record=push_record,
            kv_get=kv_get,
            kv_set=kv_set,
            log=lambda message: Actor.log.info(message),
        )
        summary = await pipeline.run()
        summary["spendingLimitReached"] = spending_limit_reached
        if charge_events:
            summary["chargeEvents"] = charge_events
        await Actor.set_value(config.RUN_SUMMARY_KEY, summary)

        counts = summary["counts"]
        boards = summary["boards"]
        preset = summary.get("preset") or {}
        parts = [
            f"{counts['recordsEmitted']} row(s) emitted",
            f"{boards['fetchedOk']}/{boards['requested']} board(s) fetched",
            f"{counts['matched']} matched from {counts['jobsScanned']} job(s)",
        ]
        if preset.get("name") and preset.get("name") != "custom":
            parts.append(f"preset: {preset['name']}")
        if summary.get("earlyStop", {}).get("triggered"):
            parts.append(f"early stop after {boards.get('processed', boards['requested'])}/{boards['requested']} boards")
        rejections = counts.get("filterRejections") or {}
        if counts.get("matched", 0) == 0 and any(rejections.values()):
            top_reasons = sorted(((k, v) for k, v in rejections.items() if v), key=lambda kv: -kv[1])[:4]
            parts.append("0 matches — rejected by " + ", ".join(f"{k}:{v}" for k, v in top_reasons))
        if inp["mode"] == "watch":
            parts.append(
                f"watch: {counts['new']} new / {counts['updated']} updated / {counts['closed']} closed"
            )
            if summary.get("state", {}).get("firstRun"):
                parts.append(f"first run ({inp['firstRunMode']})")
        if counts.get("rowsSkippedByCap"):
            parts.append(f"{counts['rowsSkippedByCap']} skipped by row cap")
        plan = summary.get("planLimits") or {}
        if plan.get("freeTierCapApplied"):
            parts.append(
                f"free-plan cap: {plan['maxResults']}/{plan['freeTierMaxResults']} rows"
            )
        if summary.get("chargeEvents"):
            parts.append("charges: " + ", ".join(f"{k}×{v}" for k, v in sorted(summary["chargeEvents"].items())))
        if summary.get("errors"):
            parts.append(f"{len(summary['errors'])} error(s) — see RUN_SUMMARY")
        message = " | ".join(parts)
        Actor.log.info(message)
        await Actor.exit(exit_code=0, status_message=message)
    except Exception as exc:  # unexpected failure: mark run failed with the reason
        Actor.log.exception(f"Actor failed: {exc}")
        await Actor.fail(exception=exc, status_message=f"Actor failed: {type(exc).__name__}: {exc}")


if __name__ == "__main__":
    asyncio.run(main())
