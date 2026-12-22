import json
from pathlib import Path

from src import config
from src.billing import (
    apply_plan_cap,
    charge_event_for,
    count_charge_events,
    resolve_free_tier_max_results,
)

ROOT = Path(__file__).parent.parent


# --------------------------------------------------------------------------- #
# Event routing
# --------------------------------------------------------------------------- #
def test_event_routing():
    assert charge_event_for({"changeType": "SEARCH"}) == "job-record"
    assert charge_event_for({"changeType": "NEW"}) == "job-record"
    assert charge_event_for({"changeType": "UPDATED"}) == "job-changed"
    assert charge_event_for({"changeType": "CLOSED"}) == "job-closed"
    assert charge_event_for({}) == "job-record"


def test_count_charge_events():
    rows = [
        {"changeType": "NEW"},
        {"changeType": "NEW"},
        {"changeType": "UPDATED"},
        {"changeType": "CLOSED"},
        {"changeType": "SEARCH"},
    ]
    assert count_charge_events(rows) == {"job-record": 3, "job-changed": 1, "job-closed": 1}


def test_pricing_json_matches_config_and_brief():
    pricing = json.loads((ROOT / ".actor" / "pricing.json").read_text())
    assert pricing["pricingModel"] == "PAY_PER_EVENT"
    events = pricing["pricingPerEvent"]["actorChargeEvents"]
    assert set(events) == {config.EVENT_RECORD, config.EVENT_CHANGED, config.EVENT_CLOSED}
    assert events["job-record"]["eventPriceUsd"] == 0.003
    assert events["job-changed"]["eventPriceUsd"] == 0.001
    assert events["job-closed"]["eventPriceUsd"] == 0.001
    assert events["job-record"]["isPrimaryEvent"] is True
    assert events["job-changed"]["isPrimaryEvent"] is False


# --------------------------------------------------------------------------- #
# Plan detection
# --------------------------------------------------------------------------- #
def test_detect_free_tier_on_platform():
    plan = config.detect_user_plan({"APIFY_IS_AT_HOME": "1"})
    assert plan["tier"] == "free" and plan["isFreeTier"] is True


def test_detect_free_tier_explicit_zero():
    plan = config.detect_user_plan({"APIFY_IS_AT_HOME": "1", "APIFY_USER_IS_PAYING": "0"})
    assert plan["isFreeTier"] is True


def test_detect_paid_plan():
    plan = config.detect_user_plan({"APIFY_IS_AT_HOME": "1", "APIFY_USER_IS_PAYING": "1"})
    assert plan["tier"] == "paid" and plan["isFreeTier"] is False


def test_detect_local_simulation():
    assert config.detect_user_plan({})["tier"] == "local"
    assert config.detect_user_plan({})["isFreeTier"] is False
    assert config.detect_user_plan({"APIFY_USER_IS_PAYING": "0"})["isFreeTier"] is True
    assert config.detect_user_plan({"APIFY_USER_IS_PAYING": "1"})["tier"] == "paid"


# --------------------------------------------------------------------------- #
# Free-plan cap
# --------------------------------------------------------------------------- #
def test_free_plan_caps_rows_to_default_20():
    plan = {"tier": "free", "isFreeTier": True}
    cap = apply_plan_cap(100, 20, plan)
    assert cap["maxResults"] == 20
    assert cap["freeTierCapApplied"] is True
    assert cap["freeTierMaxResults"] == 20
    assert cap["requestedMaxResults"] == 100


def test_free_plan_keeps_smaller_request():
    plan = {"tier": "free", "isFreeTier": True}
    assert apply_plan_cap(5, 20, plan)["maxResults"] == 5


def test_free_plan_respects_raised_cap_but_clamps_to_200():
    plan = {"tier": "free", "isFreeTier": True}
    assert apply_plan_cap(500, 50, plan)["maxResults"] == 50
    assert resolve_free_tier_max_results(9999) == 200
    assert resolve_free_tier_max_results("nope") == 20
    assert apply_plan_cap(500, 9999, plan)["maxResults"] == 200


def test_paid_and_local_run_not_capped():
    for plan in ({"tier": "paid", "isFreeTier": False}, {"tier": "local", "isFreeTier": False}):
        cap = apply_plan_cap(500, 20, plan)
        assert cap["maxResults"] == 500
        assert cap["freeTierCapApplied"] is False
