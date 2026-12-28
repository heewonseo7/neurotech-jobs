"""Persist source health and quarantine suspicious drops in job counts."""
from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

from .models import Job
from .state import source_key

STALE_DAYS = 7


def load(path: Path) -> dict:
    if not path.exists():
        return {}
    return json.loads(path.read_text()).get("sources", {})


def save(path: Path, records: dict, today: date) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"updated": today.isoformat(), "sources": records},
                              indent=2, sort_keys=True) + "\n")
    tmp.replace(path)


def record(records: dict, key: str, today: date, count: int | None,
           previous_count: int, error: str = "", *, ids: list[str] | None = None) -> bool:
    """Only a matching successful snapshot on a later day can confirm a large drop."""
    old = records.get(key, {})
    stamp = today.isoformat()
    result = {"checked": stamp, "count": count, "last_success": old.get("last_success")}
    records[key] = result
    if count is None:
        since = old.get("error_since", old.get("checked", stamp)) if old.get("status") == "error" else stamp
        result.update(status="error", error=error[:300], error_since=since)
        return False

    if (count == 0 and previous_count) or (previous_count >= 5 and count * 2 <= previous_count):
        status = "empty_pending" if count == 0 else "partial_pending"
        snapshot = sorted(ids or [])
        matches = (old.get("status") == status and old.get("count") == count
                   and old.get("pending_ids", []) == snapshot)
        if not matches or old["checked"] >= stamp:
            result.update(status=status, pending_ids=snapshot)
            return False
    result.update(status="ok", last_success=stamp)
    return True


def is_stale(job: Job, record: dict, today: date) -> bool:
    """Retain failed feeds in state so their jobs can reappear after recovery."""
    return bool(job.active and job.last_seen and record.get("status") in
                {"error", "empty_pending", "partial_pending"} and
                job.last_seen < (today - timedelta(days=STALE_DAYS)).isoformat())


def active_counts(jobs: dict[str, Job]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for job in jobs.values():
        if job.active:
            key = source_key(job)
            counts[key] = counts.get(key, 0) + 1
    return counts
