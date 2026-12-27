"""Persist source health and quarantine suspicious empty snapshots."""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from .models import Job
from .state import source_key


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
           previous_count: int, error: str = "") -> bool:
    """True when a snapshot can close absent jobs.

    One empty response from a previously populated feed is not evidence that
    all jobs closed. Require a second successful empty snapshot on a later day.
    Failures reset the confirmation; repeat runs on one day don't count.
    """
    old = records.get(key, {})
    stamp = today.isoformat()
    result = {"checked": stamp, "count": count,
              "last_success": old.get("last_success")}
    if count is None:
        result.update(status="error", error=error[:300])
        complete = False
    elif count == 0 and previous_count > 0 and not (
            old.get("status") == "empty_pending" and old.get("empty_since", stamp) < stamp):
        result.update(status="empty_pending", empty_since=old.get("empty_since", stamp)
                      if old.get("status") == "empty_pending" else stamp)
        complete = False
    else:
        result.update(status="ok", last_success=stamp)
        complete = True
    records[key] = result
    return complete


def active_counts(jobs: dict[str, Job]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for job in jobs.values():
        if job.active:
            key = source_key(job)
            counts[key] = counts.get(key, 0) + 1
    return counts
