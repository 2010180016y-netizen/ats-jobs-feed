import json
from pathlib import Path

from PIL import Image

from src.pipeline import resolve_input

ROOT = Path(__file__).parent.parent


def _json(path):
    return json.loads((ROOT / path).read_text(encoding="utf-8"))


def test_actor_json_references_existing_files():
    actor = _json(".actor/actor.json")
    assert actor["actorSpecification"] == 1
    assert actor["name"] == "ats-jobs-feed"
    assert actor["version"] == "1.1"
    for key in ("input", "output", "readme", "dockerfile", "changelog", "icon"):
        assert (ROOT / ".actor" / actor[key]).resolve().exists(), key
    for storage in actor["storages"].values():
        assert (ROOT / ".actor" / storage).resolve().exists(), storage
    assert actor["icon"] == "./icon.png"
    assert "preset" in actor["description"].lower()
    assert "visaSponsorship" in actor["description"]


def test_actor_json_categories_are_current_apify_categories():
    actor = _json(".actor/actor.json")
    cats = actor["categories"]
    assert "JOBS" in cats
    assert "MCP_SERVER" in cats
    allowed = {"JOBS", "LEAD_GENERATION", "DEVELOPER_TOOLS", "MCP_SERVER", "BUSINESS"}
    assert set(cats) <= allowed


def test_actor_icon_is_512_png():
    icon = ROOT / ".actor" / "icon.png"
    with Image.open(icon) as img:
        assert img.size == (512, 512)
        assert img.format == "PNG"


def test_input_schema_matches_resolver_keys():
    schema = _json(".actor/input_schema.json")
    props = schema["properties"]
    assert schema["schemaVersion"] == 1
    assert schema["type"] == "object"
    assert set(props) == set(resolve_input({}))
    for name, prop in props.items():
        assert prop.get("title") and prop.get("description"), name
        assert prop.get("type") in ("string", "integer", "boolean", "array"), name
    # every default must be accepted by resolve_input
    defaults = {k: v["default"] for k, v in props.items() if "default" in v}
    resolved = resolve_input(defaults)
    assert resolved["mode"] == "search"
    assert resolved["ats"] == ["greenhouse", "lever", "ashby"]


def test_input_schema_enum_values_match_config():
    from src import config
    from src.presets import PRESET_NAMES

    props = _json(".actor/input_schema.json")["properties"]
    assert props["mode"]["enum"] == list(config.MODES)
    assert props["firstRunMode"]["enum"] == list(config.FIRST_RUN_MODES)
    assert props["boardSort"]["enum"] == list(config.BOARD_SORTS)
    assert props["preset"]["enum"] == list(PRESET_NAMES)
    assert props["preset"]["default"] == "custom"


def test_dataset_schema_fields_and_views_are_consistent():
    schema = _json(".actor/dataset_schema.json")
    assert schema["actorSpecification"] == 1
    fields = schema["fields"]["properties"]
    for required in (
        "id", "ats", "boardToken", "company", "title", "url", "location", "isRemote", "workplaceType",
        "department", "team", "employmentType", "postedAt", "updatedAt", "descriptionText",
        "experienceLevel", "maxYearsRequired", "minYearsRequired", "salaryMin", "salaryMax",
        "salaryCurrency", "salaryPeriod", "salaryRaw", "rawMetadata", "recordId", "changeType",
        "changedFields", "firstSeen", "closedAt",
        "boardUrl", "roleCategory", "skills", "visaSponsorship", "postedAgeDays", "isFresh",
    ):
        assert required in fields, required
    assert fields["visaSponsorship"]["enum"] == ["sponsored", "no_sponsorship", "us_citizen_only", "unknown"]
    views = schema["views"]
    assert {"overview", "watch_changes", "entry_level", "salary", "hiring_signals", "visa_friendly"} <= set(views)
    for name, view in views.items():
        for field in view["transformation"]["fields"]:
            assert field in fields, f"view {name} references unknown field {field}"
        for field in view["display"]["properties"]:
            assert field in view["transformation"]["fields"], f"view {name} display field {field} not selected"


def test_pricing_has_three_events():
    pricing = _json(".actor/pricing.json")
    events = pricing["pricingPerEvent"]["actorChargeEvents"]
    assert list(events) == ["job-record", "job-changed", "job-closed"]


def test_key_value_store_and_output_schema_reference_existing():
    kv = _json(".actor/key_value_store_schema.json")
    assert kv["actorKeyValueStoreSchemaVersion"] == 1
    out = _json(".actor/output_schema.json")
    assert out["actorOutputSchemaVersion"] == 1
    assert "RUN_SUMMARY" in out["properties"]["summary"]["template"]
