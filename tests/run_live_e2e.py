#!/usr/bin/env python3
"""Live end-to-end validation against the real Greenhouse, Lever and Ashby APIs.

Runs real scenarios through :class:`src.pipeline.AtsJobsPipeline`:

1. ``01_keyword_search`` — remote engineering keyword search across all 3 ATS.
2. ``02_entry_level_0_1yr`` — entry-level / 0-1 year filter (includeDescription=true).
3. ``03_salary_disclosed_only`` — salary-disclosed only + minimum annual USD.
4. ``04_new_and_closed_watch`` — watch mode, 2 runs: round 1 stores the snapshot
   (emitAll → NEW), round 2 applies a *simulated* mutation to the fetched
   payloads (one job's title changed, jobs removed, one job added) and checks
   that UPDATED (changedFields), CLOSED (closedAt) and NEW rows are emitted.
5. ``05_preset_entry_level_remote`` — the one-click preset (remote entry/intern, 0-1 yrs).
6. ``06_preset_ai_startup_jobs`` — preset: AI/ML boards, engineering + data/ML roles.
7. ``07_preset_salary_disclosed_100k`` — preset: salary-disclosed, $100k+/year.
8. ``08_preset_hiring_signals_new_7d`` — preset: jobs posted in the last 7 days.
9. ``09_role_skills_visa_fields`` — new fields live: roleCategories filter, skills,
   visaSponsorship and the visaFriendlyOnly filter.

Writes / refreshes in the project root:

* ``sample_output.json`` — real emitted rows (a compact sample across scenarios)
* ``validation_report.json`` — inputs, run summaries, checks and pass/fail

Usage::

    python3 -m tests.run_live_e2e
    python3 tests/run_live_e2e.py
"""

from __future__ import annotations

import asyncio
import copy
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src import config  # noqa: E402
from src.clients import AtsHttpClient, BoardFetchResult  # noqa: E402
from src.pipeline import AtsJobsPipeline, load_boards_db, resolve_input  # noqa: E402


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


class MemoryHarness:
    """In-memory push_record / kv_get / kv_set callbacks."""

    def __init__(self) -> None:
        self.rows: list[dict[str, Any]] = []
        self.kv: dict[str, Any] = {}

    async def push(self, record: dict[str, Any]) -> None:
        self.rows.append(record)

    async def get(self, key: str) -> Any:
        return copy.deepcopy(self.kv.get(key))

    async def set(self, key: str, value: Any) -> None:
        self.kv[key] = copy.deepcopy(value)


class RecordingRealClient:
    """Wraps the real AtsHttpClient and records the raw payload of every OK board."""

    def __init__(self, inner: AtsHttpClient) -> None:
        self.inner = inner
        self.payloads: dict[tuple[str, str], list[dict[str, Any]]] = {}

    def fetch_board(self, ats: str, token: str, include_content: bool = False) -> BoardFetchResult:
        result = self.inner.fetch_board(ats, token, include_content=include_content)
        if result.ok:
            self.payloads[(ats, token)] = copy.deepcopy(result.jobs)
        return result

    def close(self) -> None:  # kept open across scenarios
        pass


class FakeClient:
    """Serves mutated payloads for the simulated round 2 of the watch scenario."""

    def __init__(self, payloads: dict[tuple[str, str], list[dict[str, Any]]]) -> None:
        self.payloads = payloads

    def fetch_board(self, ats: str, token: str, include_content: bool = False) -> BoardFetchResult:
        payload = self.payloads.get((ats, token))
        if payload is None:
            return BoardFetchResult(ats=ats, token=token, ok=False, error="HTTP 404", status_code=404)
        return BoardFetchResult(ats=ats, token=token, ok=True, jobs=copy.deepcopy(payload), status_code=200)

    def close(self) -> None:
        pass


async def run_pipeline(raw_input: dict[str, Any], client: Any, harness: MemoryHarness, db: dict[str, Any]) -> dict[str, Any]:
    inp = resolve_input(raw_input)
    pipeline = AtsJobsPipeline(
        inp,
        push_record=harness.push,
        kv_get=harness.get,
        kv_set=harness.set,
        client=client,
        boards_db=db,
        plan={"tier": "local", "isFreeTier": False},
    )
    return await pipeline.run()


def _trim_rows(rows: list[dict[str, Any]], limit: int) -> list[dict[str, Any]]:
    return rows[:limit]


def enrichment_checks(rows: list[dict[str, Any]]) -> dict[str, bool]:
    """v1.1.0 fields present and well-formed on every emitted row."""
    return {
        "allHaveBoardUrl": all(isinstance(r.get("boardUrl"), str) and r["boardUrl"].startswith("https://") for r in rows),
        "allHaveRoleCategory": all(r.get("roleCategory") in config.ROLE_CATEGORIES for r in rows),
        "allHaveVisaStatus": all(r.get("visaSponsorship") in config.VISA_STATUSES for r in rows),
        "allHaveSkillsList": all(isinstance(r.get("skills"), list) for r in rows),
        "allHavePostedAgeDays": all(isinstance(r.get("postedAgeDays"), int) and r["postedAgeDays"] >= 0 for r in rows),
        "allHaveIsFreshBool": all(isinstance(r.get("isFresh"), bool) for r in rows),
    }


def enrichment_coverage(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Field coverage numbers across a set of emitted rows."""
    from collections import Counter

    visa = Counter(r.get("visaSponsorship") or "unknown" for r in rows)
    roles = Counter(r.get("roleCategory") or "other" for r in rows)
    return {
        "rows": len(rows),
        "visaSponsorship": dict(visa),
        "roleCategory": dict(roles),
        "rowsWithSkills": sum(1 for r in rows if r.get("skills")),
        "avgSkillsPerRow": round(sum(len(r.get("skills") or []) for r in rows) / max(1, len(rows)), 2),
        "rowsWithBoardUrl": sum(1 for r in rows if r.get("boardUrl")),
        "rowsFresh7d": sum(1 for r in rows if r.get("isFresh")),
    }


def scenario_checks_first(name: str, rows: list[dict[str, Any]], inp: dict[str, Any]) -> dict[str, bool]:
    checks: dict[str, bool] = {
        "emittedRows>0": len(rows) > 0,
        "allChangeTypeSEARCH": all(r.get("changeType") == "SEARCH" for r in rows),
        "allHaveUrlAndTitle": all(r.get("url") and r.get("title") for r in rows),
    }
    if inp.get("remoteOnly"):
        checks["allRemote"] = all(r.get("isRemote") is True for r in rows)
    if inp.get("keywords"):
        def _blob(r: dict[str, Any]) -> str:
            parts = [r.get("title") or "", r.get("department") or "", r.get("team") or "",
                     r.get("company") or "", r.get("location") or "", r.get("descriptionText") or ""]
            return "\n".join(str(p) for p in parts if p).lower()

        checks["allMatchKeyword"] = all(any(k.lower() in _blob(r) for k in inp["keywords"]) for r in rows)
    return checks


async def main() -> int:
    started = time.monotonic()
    db = load_boards_db()
    real_client = AtsHttpClient()
    recording = RecordingRealClient(real_client)
    report: dict[str, Any] = {
        "generatedAt": now_iso(),
        "actor": config.ACTOR_NAME,
        "actorVersion": config.ACTOR_VERSION,
        "boardsDb": {"count": db.get("count"), "totalJobs": db.get("totalJobs"), "byAts": db.get("byAts")},
        "scenarios": [],
    }
    samples: list[dict[str, Any]] = []
    seen_sample_ids: set[str] = set()
    all_rows: list[dict[str, Any]] = []

    def add_samples(rows: list[dict[str, Any]], limit: int) -> None:
        added = 0
        for row in rows:
            key = f"{row.get('recordId')}|{row.get('changeType')}"
            if key in seen_sample_ids:
                continue
            seen_sample_ids.add(key)
            samples.append(row)
            added += 1
            if added >= limit:
                break

    try:
        # ------------------------------------------------------------------ #
        # 01 — keyword search (remote engineering)
        # ------------------------------------------------------------------ #
        inp1 = {
            "mode": "search",
            "boards": ["greenhouse:stripe", "greenhouse:cloudflare", "ashby:snowflake", "ashby:linear", "lever:palantir"],
            "keywords": ["software engineer", "backend", "frontend", "data engineer", "developer"],
            "excludeKeywords": ["intern"],
            "remoteOnly": True,
            "postedWithinDays": 30,
            "maxResults": 20,
        }
        h1 = MemoryHarness()
        s1 = await run_pipeline(inp1, recording, h1, db)
        checks1 = scenario_checks_first("01", h1.rows, resolve_input(inp1))
        report["scenarios"].append({
            "id": "01_keyword_search", "title": "Remote engineering keyword search (3 ATS)",
            "input": inp1, "summary": s1, "checks": checks1, "passed": all(checks1.values()),
            "sampleRecordIds": [r["recordId"] for r in h1.rows[:5]],
        })
        add_samples(h1.rows, 4)
        print(f"01 keyword search: {len(h1.rows)} rows · passed={all(checks1.values())}")

        # ------------------------------------------------------------------ #
        # 02 — entry level / 0-1 years
        # ------------------------------------------------------------------ #
        inp2 = {
            "mode": "search",
            "boards": [
                "ashby:linear", "ashby:replit", "ashby:gamma", "ashby:miro", "ashby:posthog", "ashby:supabase", "ashby:perplexity",
                "greenhouse:airtable", "greenhouse:planetscale", "greenhouse:calendly", "greenhouse:vercel",
                "greenhouse:duolingo", "greenhouse:asana", "greenhouse:figma",
            ],
            "experienceLevels": ["entry", "intern"],
            "maxYearsRequired": 1,
            "includeDescription": True,
            "maxResults": 30,
        }
        h2 = MemoryHarness()
        s2 = await run_pipeline(inp2, recording, h2, db)
        checks2 = scenario_checks_first("02", h2.rows, resolve_input(inp2))
        checks2["allEntryOrIntern"] = all(r.get("experienceLevel") in ("entry", "intern") for r in h2.rows)
        checks2["allWithinMaxYears"] = all(
            (r.get("maxYearsRequired") is not None and r.get("maxYearsRequired") <= 1)
            or (r.get("maxYearsRequired") is None and r.get("experienceLevel") in ("entry", "intern"))
            for r in h2.rows
        )
        checks2["descriptionsIncluded"] = all(r.get("descriptionText") for r in h2.rows)
        report["scenarios"].append({
            "id": "02_entry_level_0_1yr", "title": "Entry-level / 0-1 year filter (#1 competitor complaint)",
            "input": inp2, "summary": s2, "checks": checks2, "passed": all(checks2.values()),
            "sampleRecordIds": [r["recordId"] for r in h2.rows[:5]],
        })
        add_samples(h2.rows, 4)
        print(f"02 entry level: {len(h2.rows)} rows · passed={all(checks2.values())}")

        # ------------------------------------------------------------------ #
        # 03 — salary disclosed only
        # ------------------------------------------------------------------ #
        inp3 = {
            "mode": "search",
            "ats": ["ashby"],
            "boards": ["ashby:snowflake", "ashby:ramp", "ashby:notion", "ashby:perplexity", "ashby:sierra"],
            "keywords": ["engineer"],
            "salaryOnly": True,
            "minSalaryUsd": 120000,
            "remoteOnly": False,
            "maxResults": 20,
        }
        h3 = MemoryHarness()
        s3 = await run_pipeline(inp3, recording, h3, db)
        checks3 = scenario_checks_first("03", h3.rows, resolve_input(inp3))
        checks3["allSalaryPresent"] = all(r.get("salaryMin") is not None or r.get("salaryMax") is not None for r in h3.rows)
        checks3["allMeetMinSalaryUsd"] = all(
            (r.get("salaryUsdMax") or r.get("salaryUsdMin") or 0) >= 120000 for r in h3.rows
        )
        checks3["allStructuredSalarySource"] = all(r.get("salarySource") == "ashby_compensation" for r in h3.rows)
        report["scenarios"].append({
            "id": "03_salary_disclosed_only", "title": "Salary-disclosed only + minimum annual USD",
            "input": inp3, "summary": s3, "checks": checks3, "passed": all(checks3.values()),
            "sampleRecordIds": [r["recordId"] for r in h3.rows[:5]],
        })
        add_samples(h3.rows, 4)
        print(f"03 salary disclosed: {len(h3.rows)} rows · passed={all(checks3.values())}")

        # ------------------------------------------------------------------ #
        # 04 — watch mode, 2 rounds with simulated change/close in round 2
        # ------------------------------------------------------------------ #
        inp4 = {
            "mode": "watch",
            "firstRunMode": "emitAll",
            "boards": ["ashby:linear", "lever:hive", "greenhouse:vercel"],
            "includeDescription": False,
            "maxResults": 500,
            "snapshotKey": "live-e2e-watch-state",
        }
        h4 = MemoryHarness()
        s4a = await run_pipeline(inp4, recording, h4, db)
        round1_rows = list(h4.rows)
        round1_types = {r.get("changeType") for r in round1_rows}

        # --- simulate changes on the real payloads fetched in round 1 --------
        mutated: dict[tuple[str, str], list[dict[str, Any]]] = {}
        simulated: dict[str, Any] = {"updated": [], "closed": [], "new": []}
        for (ats, token), jobs in recording.payloads.items():
            if f"{ats}:{token}" not in inp4["boards"]:
                continue
            jobs = copy.deepcopy(jobs)
            if len(jobs) >= 3:
                if ats == "ashby":
                    jobs[0]["title"] = str(jobs[0].get("title") or "") + " [updated:simulated]"
                    simulated["updated"].append(f"{ats}:{token}:{jobs[0].get('id')}")
                    simulated["closed"].append(f"{ats}:{token}:{jobs[1].get('id')}")
                    del jobs[1]
                elif ats == "lever":
                    jobs[0]["text"] = str(jobs[0].get("text") or "") + " [updated:simulated]"
                    simulated["updated"].append(f"{ats}:{token}:{jobs[0].get('id')}")
                    simulated["closed"].append(f"{ats}:{token}:{jobs[1].get('id')}")
                    del jobs[1]
                elif ats == "greenhouse":
                    jobs[0]["title"] = str(jobs[0].get("title") or "") + " [updated:simulated]"
                    simulated["updated"].append(f"{ats}:{token}:{jobs[0].get('id')}")
                    simulated["closed"].append(f"{ats}:{token}:{jobs[1].get('id')}")
                    del jobs[1]
                    clone = copy.deepcopy(jobs[0])
                    clone["id"] = 999999001
                    clone["title"] = "Simulated New Role (round 2)"
                    clone["absolute_url"] = "https://example.invalid/simulated-new-role"
                    clone["first_published"] = now_iso()
                    clone["updated_at"] = now_iso()
                    jobs.append(clone)
                    simulated["new"].append(f"{ats}:{token}:999999001")
            mutated[(ats, token)] = jobs

        h4.rows.clear()
        fake_client = FakeClient(mutated)
        s4b = await run_pipeline(inp4, fake_client, h4, db)
        round2_rows = list(h4.rows)
        r2_types = [r.get("changeType") for r in round2_rows]
        updated_rows = [r for r in round2_rows if r.get("changeType") == "UPDATED"]
        closed_rows = [r for r in round2_rows if r.get("changeType") == "CLOSED"]
        new_rows = [r for r in round2_rows if r.get("changeType") == "NEW"]

        checks4 = {
            "round1_savedSnapshot": s4a.get("state", {}).get("newRecords", 0) == len(round1_rows) and len(round1_rows) > 0,
            "round1_allNEW": round1_types == {"NEW"},
            "round2_emittedRows": len(round2_rows) > 0,
            "round2_hasUPDATED": len(updated_rows) >= 1,
            "round2_hasCLOSED": len(closed_rows) >= 1,
            "round2_hasNEW": len(new_rows) >= 1,
            "UPDATED_hasChangedFields": all("title" in (r.get("changedFields") or []) for r in updated_rows),
            "CLOSED_hasClosedAt": all(r.get("closedAt") for r in closed_rows),
            "round2_unchangedNotEmitted": "UNCHANGED" not in r2_types,
            "round2CountsMatch": s4b["counts"]["updated"] == len(updated_rows)
            and s4b["counts"]["closed"] == len(closed_rows) and s4b["counts"]["new"] == len(new_rows),
        }
        report["scenarios"].append({
            "id": "04_new_and_closed_watch",
            "title": "Watch mode 2 rounds — snapshot → simulated update/close/new",
            "input": inp4,
            "round1": {"summary": s4a, "rows": len(round1_rows), "types": sorted(round1_types)},
            "round2": {"summary": s4b, "rows": len(round2_rows), "types": sorted(set(r2_types))},
            "simulated": simulated,
            "checks": checks4, "passed": all(checks4.values()),
            "sampleRecordIds": [r["recordId"] + ":" + str(r.get("changeType")) for r in round2_rows[:8]],
        })
        add_samples([r for r in round2_rows if r.get("changeType") == "UPDATED"], 2)
        add_samples([r for r in round2_rows if r.get("changeType") == "CLOSED"], 2)
        add_samples([r for r in round2_rows if r.get("changeType") == "NEW"], 2)
        add_samples([r for r in round1_rows if r.get("changeType") == "NEW"], 1)
        print(
            f"04 watch: round1 {len(round1_rows)} NEW · round2 {len(round2_rows)} rows "
            f"(updated {len(updated_rows)}, closed {len(closed_rows)}, new {len(new_rows)}) · passed={all(checks4.values())}"
        )
        all_rows.extend(h1.rows)
        all_rows.extend(h2.rows)
        all_rows.extend(h3.rows)
        all_rows.extend(round1_rows)
        all_rows.extend(round2_rows)

        # ------------------------------------------------------------------ #
        # 05 — preset: entry_level_remote (one-click preset)
        # ------------------------------------------------------------------ #
        inp5 = {"preset": "entry_level_remote"}
        h5 = MemoryHarness()
        s5 = await run_pipeline(inp5, recording, h5, db)
        checks5 = {
            "emittedRows>0": len(h5.rows) > 0,
            "presetApplied": s5["preset"]["name"] == "entry_level_remote",
            "allRemote": all(r.get("isRemote") is True for r in h5.rows),
            "allEntryOrIntern": all(r.get("experienceLevel") in ("entry", "intern") for r in h5.rows),
            "allWithinMaxYears": all(
                (r.get("maxYearsRequired") is not None and r.get("maxYearsRequired") <= 1)
                or (r.get("maxYearsRequired") is None and r.get("experienceLevel") in ("entry", "intern"))
                for r in h5.rows
            ),
            "allPostedWithin30Days": all(isinstance(r.get("postedAgeDays"), int) and r["postedAgeDays"] <= 30 for r in h5.rows),
        }
        checks5.update(enrichment_checks(h5.rows))
        report["scenarios"].append({
            "id": "05_preset_entry_level_remote", "title": "Preset entry_level_remote — remote entry-level / intern jobs (0-1 yrs)",
            "input": inp5, "summary": s5, "checks": checks5, "passed": all(checks5.values()),
            "sampleRecordIds": [r["recordId"] for r in h5.rows[:5]],
        })
        add_samples(h5.rows, 3)
        all_rows.extend(h5.rows)
        print(f"05 preset entry_level_remote: {len(h5.rows)} rows · passed={all(checks5.values())} · {s5['durationSeconds']}s")

        # ------------------------------------------------------------------ #
        # 06 — preset: ai_startup_jobs
        # ------------------------------------------------------------------ #
        inp6 = {"preset": "ai_startup_jobs"}
        h6 = MemoryHarness()
        s6 = await run_pipeline(inp6, recording, h6, db)
        ai_tokens = {str(b["token"]).lower() for b in db["boards"] if b.get("industry") == "AI / Machine Learning"}
        checks6 = {
            "emittedRows>0": len(h6.rows) > 0,
            "presetApplied": s6["preset"]["name"] == "ai_startup_jobs",
            "allFromAiBoards": all(str(r.get("boardToken")).lower() in ai_tokens for r in h6.rows),
            "allRoleCategoriesAllowed": all(r.get("roleCategory") in ("engineering", "data_ml") for r in h6.rows),
            "allPostedWithin30Days": all(isinstance(r.get("postedAgeDays"), int) and r["postedAgeDays"] <= 30 for r in h6.rows),
        }
        checks6.update(enrichment_checks(h6.rows))
        report["scenarios"].append({
            "id": "06_preset_ai_startup_jobs", "title": "Preset ai_startup_jobs — engineering & data/ML roles on AI/ML boards",
            "input": inp6, "summary": s6, "checks": checks6, "passed": all(checks6.values()),
            "sampleRecordIds": [r["recordId"] for r in h6.rows[:5]],
        })
        add_samples(h6.rows, 3)
        all_rows.extend(h6.rows)
        print(f"06 preset ai_startup_jobs: {len(h6.rows)} rows · passed={all(checks6.values())} · {s6['durationSeconds']}s")

        # ------------------------------------------------------------------ #
        # 07 — preset: salary_disclosed_100k
        # ------------------------------------------------------------------ #
        inp7 = {"preset": "salary_disclosed_100k"}
        h7 = MemoryHarness()
        s7 = await run_pipeline(inp7, recording, h7, db)
        checks7 = {
            "emittedRows>0": len(h7.rows) > 0,
            "presetApplied": s7["preset"]["name"] == "salary_disclosed_100k",
            "allSalaryPresent": all(r.get("salaryMin") is not None or r.get("salaryMax") is not None for r in h7.rows),
            "allMeetMinSalaryUsd100k": all((r.get("salaryUsdMax") or r.get("salaryUsdMin") or 0) >= 100000 for r in h7.rows),
            "allPostedWithin45Days": all(isinstance(r.get("postedAgeDays"), int) and r["postedAgeDays"] <= 45 for r in h7.rows),
        }
        checks7.update(enrichment_checks(h7.rows))
        report["scenarios"].append({
            "id": "07_preset_salary_disclosed_100k", "title": "Preset salary_disclosed_100k — salary-disclosed jobs paying $100k+/year",
            "input": inp7, "summary": s7, "checks": checks7, "passed": all(checks7.values()),
            "sampleRecordIds": [r["recordId"] for r in h7.rows[:5]],
        })
        add_samples(h7.rows, 3)
        all_rows.extend(h7.rows)
        print(f"07 preset salary_disclosed_100k: {len(h7.rows)} rows · passed={all(checks7.values())} · {s7['durationSeconds']}s")

        # ------------------------------------------------------------------ #
        # 08 — preset: hiring_signals_new_7d
        # ------------------------------------------------------------------ #
        inp8 = {"preset": "hiring_signals_new_7d"}
        h8 = MemoryHarness()
        s8 = await run_pipeline(inp8, recording, h8, db)
        posted8 = [r.get("postedAt") or "" for r in h8.rows]
        checks8 = {
            "emittedRows>0": len(h8.rows) > 0,
            "presetApplied": s8["preset"]["name"] == "hiring_signals_new_7d",
            "allFresh7d": all(r.get("isFresh") is True and isinstance(r.get("postedAgeDays"), int) and r["postedAgeDays"] <= 7 for r in h8.rows),
            "sortedNewestFirst": posted8 == sorted(posted8, reverse=True),
        }
        checks8.update(enrichment_checks(h8.rows))
        report["scenarios"].append({
            "id": "08_preset_hiring_signals_new_7d", "title": "Preset hiring_signals_new_7d — fresh hiring signals (posted in last 7 days)",
            "input": inp8, "summary": s8, "checks": checks8, "passed": all(checks8.values()),
            "sampleRecordIds": [r["recordId"] for r in h8.rows[:5]],
        })
        add_samples(h8.rows, 3)
        all_rows.extend(h8.rows)
        print(f"08 preset hiring_signals_new_7d: {len(h8.rows)} rows · passed={all(checks8.values())} · {s8['durationSeconds']}s")

        # ------------------------------------------------------------------ #
        # 09 — new fields live: roleCategories, skills, visaSponsorship filter
        # ------------------------------------------------------------------ #
        boards9 = ["ashby:linear", "ashby:supabase", "ashby:posthog", "ashby:gamma", "ashby:ramp", "ashby:harvey"]
        inp9 = {
            "mode": "search", "ats": ["ashby"], "boards": boards9,
            "keywords": ["engineer"], "roleCategories": ["engineering"], "maxResults": 40,
        }
        h9 = MemoryHarness()
        s9 = await run_pipeline(inp9, recording, h9, db)
        checks9 = {
            "emittedRows>0": len(h9.rows) > 0,
            "allRoleEngineering": all(r.get("roleCategory") == "engineering" for r in h9.rows),
            "anySkillsTagged": any(r.get("skills") for r in h9.rows),
            "visaStatusValid": all(r.get("visaSponsorship") in config.VISA_STATUSES for r in h9.rows),
        }
        # visaFriendlyOnly filter: every emitted row must be 'sponsored' (0 rows means none matched)
        inp10 = {
            "mode": "search", "ats": ["ashby"], "boards": boards9,
            "keywords": ["engineer"], "visaFriendlyOnly": True, "maxResults": 40,
        }
        h10 = MemoryHarness()
        s10 = await run_pipeline(inp10, recording, h10, db)
        checks9["visaFriendlyOnly_allSponsored"] = all(r.get("visaSponsorship") == "sponsored" for r in h10.rows)
        checks9["visaFriendlyOnly_filterRecorded"] = (
            len(h10.rows) > 0 or s10["counts"]["filterRejections"]["visaFriendlyOnly"] > 0 or s10["counts"]["matched"] == 0
        )
        report["scenarios"].append({
            "id": "09_role_skills_visa_fields", "title": "New fields live: roleCategories filter, skills tags, visaSponsorship + visaFriendlyOnly filter",
            "input": inp9, "summary": s9, "visaFriendlyRun": {"input": inp10, "summary": s10, "rows": len(h10.rows)},
            "checks": checks9, "passed": all(checks9.values()),
            "sampleRecordIds": [r["recordId"] for r in h9.rows[:5]],
        })
        add_samples(h9.rows, 2)
        all_rows.extend(h9.rows)
        # a few illustrative samples: rows with a stated visa policy / rich skill tags
        known_visa = [
            r for r in all_rows
            if r.get("visaSponsorship") in ("sponsored", "no_sponsorship", "us_citizen_only") and r.get("changeType") != "CLOSED"
        ]
        add_samples(known_visa, 2)
        skilled = [r for r in h6.rows + h9.rows if len(r.get("skills") or []) >= 4]
        add_samples(skilled, 2)
        print(
            f"09 role/skills/visa: {len(h9.rows)} rows · visaFriendlyOnly → {len(h10.rows)} rows · passed={all(checks9.values())}"
        )
    finally:
        real_client.close()

    report["allPassed"] = all(s["passed"] for s in report["scenarios"])
    report["durationSeconds"] = round(time.monotonic() - started, 1)
    report["enrichmentCoverage"] = enrichment_coverage(all_rows)

    (ROOT / "validation_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    (ROOT / "sample_output.json").write_text(json.dumps(samples, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"wrote validation_report.json and sample_output.json ({len(samples)} sample rows) · allPassed={report['allPassed']}")
    return 0 if report["allPassed"] else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
