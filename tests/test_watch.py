from datetime import datetime, timezone

from src import config
from src.watch import diff_and_update, filter_signature, fingerprint, snapshot_fields

NOW = datetime(2026, 12, 23, 1, 0, 0, tzinfo=timezone.utc)
LATER = datetime(2026, 12, 24, 1, 0, 0, tzinfo=timezone.utc)


def make_record(job_id="1", token="acme", **overrides):
    record = {
        "recordId": f"greenhouse:{token}:{job_id}",
        "id": job_id,
        "ats": "greenhouse",
        "boardToken": token,
        "company": "Acme",
        "title": "Software Engineer",
        "url": f"https://boards.greenhouse.io/{token}/jobs/{job_id}",
        "location": "Remote - US",
        "isRemote": True,
        "workplaceType": "remote",
        "department": "Engineering",
        "team": None,
        "employmentType": "Full-time",
        "postedAt": "2026-12-01T00:00:00Z",
        "updatedAt": "2026-12-01T00:00:00Z",
        "descriptionText": None,
        "experienceLevel": "mid",
        "minYearsRequired": 2,
        "maxYearsRequired": 4,
        "salaryMin": 100000,
        "salaryMax": 130000,
        "salaryCurrency": "USD",
        "salaryPeriod": "year",
        "salaryRaw": "USD 100,000 - 130,000",
    }
    record.update(overrides)
    return record


def _run(records, state, **kw):
    kw.setdefault("board_outcomes", {"greenhouse:acme": True})
    kw.setdefault("scanned_boards", {"greenhouse:acme"})
    kw.setdefault("filter_sig", "sig-a")
    kw.setdefault("now", NOW)
    return diff_and_update(records, state, **kw)


def test_first_run_all_new():
    events, state, counts = _run([make_record("1"), make_record("2")], None)
    assert counts == {"new": 2, "updated": 0, "unchanged": 0, "closed": 0}
    assert all(e["changeType"] == "NEW" for e in events)
    assert len(state["records"]) == 2
    assert state["filterSignature"] == "sig-a"
    assert events[0]["firstSeen"] == "2026-12-23T01:00:00Z"


def test_second_run_unchanged_emits_nothing():
    records, state, _ = _run([make_record("1")], None)
    events, state2, counts = _run([make_record("1")], state, now=LATER)
    assert events == []
    assert counts == {"new": 0, "updated": 0, "unchanged": 1, "closed": 0}
    assert state2["records"]["greenhouse:acme:1"]["firstSeenAt"] == "2026-12-23T01:00:00Z"
    assert state2["records"]["greenhouse:acme:1"]["lastSeenAt"] == "2026-12-24T01:00:00Z"


def test_updated_detects_changed_fields():
    _, state, _ = _run([make_record("1")], None)
    changed = make_record("1", salaryMax=150000, title="Senior Software Engineer")
    events, state2, counts = _run([changed], state, now=LATER)
    assert counts["updated"] == 1 and counts["new"] == 0
    assert len(events) == 1
    assert events[0]["changeType"] == "UPDATED"
    assert set(events[0]["changedFields"]) == {"salaryMax", "title"}
    assert events[0]["firstSeen"] == "2026-12-23T01:00:00Z"  # preserved
    assert state2["records"]["greenhouse:acme:1"]["fingerprint"] != state["records"]["greenhouse:acme:1"]["fingerprint"]


def test_closed_when_job_disappears_from_board():
    _, state, _ = _run([make_record("1"), make_record("2")], None)
    events, state2, counts = _run([make_record("1")], state, now=LATER)
    assert counts["closed"] == 1
    closed = [e for e in events if e["changeType"] == "CLOSED"]
    assert len(closed) == 1
    assert closed[0]["recordId"] == "greenhouse:acme:2"
    assert closed[0]["closedAt"] == "2026-12-24T01:00:00Z"
    assert closed[0]["title"] == "Software Engineer"
    assert closed[0]["firstSeen"] == "2026-12-23T01:00:00Z"
    assert "greenhouse:acme:2" not in state2["records"]


def test_failed_board_never_closes_jobs():
    _, state, _ = _run([make_record("1")], None)
    events, state2, counts = _run(
        [], state, board_outcomes={"greenhouse:acme": False}, now=LATER
    )
    assert counts["closed"] == 0 and events == []
    # the record stays in the snapshot until its board can be fetched again
    assert "greenhouse:acme:1" in state2["records"]


def test_unscanned_board_never_closes_jobs():
    _, state, _ = _run([make_record("1"), make_record("2", token="other")], None,
                       board_outcomes={"greenhouse:acme": True, "greenhouse:other": True},
                       scanned_boards={"greenhouse:acme", "greenhouse:other"})
    # next run only scans `acme`
    events, state2, counts = _run(
        [make_record("1")], state,
        board_outcomes={"greenhouse:acme": True},
        scanned_boards={"greenhouse:acme"},
        filter_sig="sig-a",
        now=LATER,
    )
    assert counts["closed"] == 0  # scanned_boards changed → signature differs → reset only
    assert "greenhouse:other:2" in state2["records"]


def test_filter_change_resets_snapshot_without_closed():
    _, state, _ = _run([make_record("1"), make_record("2")], None)
    events, state2, counts = _run([make_record("1")], state, filter_sig="sig-b", now=LATER)
    assert counts["closed"] == 0
    assert events == []  # job 1 is unchanged
    assert set(state2["records"]) == {"greenhouse:acme:1"}  # snapshot reset to current selection
    assert state2["filterSignature"] == "sig-b"


def test_filter_signature_is_order_insensitive():
    a = filter_signature({"keywords": ["a", "b"]}, ["greenhouse:x", "ashby:y"])
    b = filter_signature({"keywords": ["a", "b"]}, ["ashby:y", "greenhouse:x"])
    assert a == b
    assert a != filter_signature({"keywords": ["a"]}, ["greenhouse:x", "ashby:y"])


def test_fingerprint_ignores_non_watch_fields():
    base = make_record("1")
    f1 = fingerprint(snapshot_fields(base))
    extra = make_record("1", descriptionText="new text", scrapedAt="2026-12-24T00:00:00Z", salaryUsdMax=999)
    f2 = fingerprint(snapshot_fields(extra))
    assert f1 == f2


def test_state_prunes_old_records():
    _, state, _ = _run([make_record("1")], None)
    far_future = datetime(2027, 6, 1, tzinfo=timezone.utc)
    _, state2, counts = _run([], state, now=far_future)
    # closed first, then pruned
    assert state2["records"] == {}


def test_max_records_cap():
    records = [make_record(str(i)) for i in range(5)]
    _, state, _ = _run(records, None, max_records=3)
    assert len(state["records"]) == 3


def test_closed_row_defaults_for_v11_fields():
    _, state, _ = _run([make_record("1")], None)
    events, _state2, _counts = _run([], state, now=LATER)
    closed = [e for e in events if e["changeType"] == "CLOSED"][0]
    assert isinstance(closed["skills"], list)
    assert closed["postedAgeDays"] is None and closed["isFresh"] is False
    assert closed["roleCategory"] in config.ROLE_CATEGORIES
    assert closed["visaSponsorship"] in config.VISA_STATUSES
    assert closed["boardUrl"] == "https://boards.greenhouse.io/acme"
