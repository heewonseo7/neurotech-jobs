"""Persistent job state: what is open, when it was first seen, when it closed.

data/jobs.json is the source of truth. Every run:
  - jobs seen today keep their first_seen and get last_seen = today
  - jobs not seen today (for companies that fetched successfully) are closed
  - closed jobs older than PRUNE_DAYS are dropped
Companies whose fetch failed are left untouched, so a flaky API never
mass-closes a company's jobs.
"""
from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

from .models import Job

PRUNE_DAYS = 60


def load(path: Path) -> dict[str, Job]:
    if not path.exists():
        return {}
    raw = json.loads(path.read_text() or "{}")
    return {d["id"]: Job.from_dict(d) for d in raw.get("jobs", [])}


def save(path: Path, jobs: dict[str, Job], today: date) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    ordered = sorted(jobs.values(), key=lambda j: (j.company.lower(), j.title.lower()))
    payload = {
        "updated": today.isoformat(),
        "count_open": sum(1 for j in ordered if j.active),
        "jobs": [j.to_dict() for j in ordered],
    }
    path.write_text(json.dumps(payload, indent=1, ensure_ascii=False) + "\n")


def source_key(job: Job) -> str:
    """Which feed a job came from. Manual entries form one feed."""
    return "manual" if job.source == "manual" else f"{job.company}|{job.source}"


def merge(
    existing: dict[str, Job],
    fetched: list[Job],
    ok_sources: set[str],
    today: date,
) -> tuple[dict[str, Job], dict[str, int]]:
    """Merge one run's results into the stored state.

    ok_sources: source keys (see source_key) whose data is complete for this
    run. Only jobs from those feeds get closed when missing.
    """
    t = today.isoformat()
    out = dict(existing)
    stats = {"new": 0, "closed": 0, "reopened": 0, "pruned": 0}
    seen: set[str] = set()
    known_sources = {source_key(j) for j in existing.values()}

    for job in fetched:
        seen.add(job.id)
        old = out.get(job.id)
        if old is None:
            job.first_seen = t
            job.baseline = source_key(job) not in known_sources and job.source != "manual"
            stats["new"] += 1
        else:
            job.first_seen = old.first_seen or t
            job.baseline = old.baseline
            job.posted_at = job.posted_at or old.posted_at
            if not old.active:
                stats["reopened"] += 1
        job.last_seen = t
        job.closed_at = None
        out[job.id] = job

    for jid, job in list(out.items()):
        if jid in seen or not job.active:
            continue
        if source_key(job) in ok_sources:
            job.closed_at = t
            stats["closed"] += 1

    cutoff = (today - timedelta(days=PRUNE_DAYS)).isoformat()
    for jid, job in list(out.items()):
        if job.closed_at and job.closed_at < cutoff:
            del out[jid]
            stats["pruned"] += 1

    return out, stats
