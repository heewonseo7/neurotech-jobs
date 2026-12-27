"""Generate a compact, public data feed for the static job board."""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from . import classify, health, programs, reu, state
from .models import Job


def payload(root: Path, jobs: list[Job], today: date, companies: list[dict]) -> dict:
    include_all = {c["name"] for c in companies if c.get("include_all")}
    sources = health.load(root / "data/source_health.json")
    rows = []
    for job in jobs:
        if not job.active or not classify.is_listed(job, job.company in include_all):
            continue
        record = sources.get(state.source_key(job), {})
        rows.append({
            "id": job.id, "title": job.title, "host": job.company, "url": job.url,
            "location": job.location, "kind": "job", "level": job.level,
            "track": job.track, "flags": job.flags, "posted": job.posted_at,
            "first_seen": job.first_seen, "last_seen": job.last_seen,
            "source_status": record.get("status", "unreported"),
        })
    curated = programs.catalog(root)
    cache = reu.load_cache(root / reu.CACHE_PATH)
    for p in curated:
        rows.append({
            "title": p["title"], "host": p["host"], "url": p["website"],
            "location": p["location"], "kind": "program", "level": "Undergraduate",
            "track": p["focus"] or "Neuroscience & Research",
            "deadline": p["deadline"], "cycle": p["cycle"],
            "status": reu.program_status(p, today), "verified_on": p["verified_on"],
            "source_url": p.get("source_url", p["website"]),
        })
    if cache:
        for p in reu.listed_sites(root, cache):
            rows.append({
                "title": p["title"], "host": p["host"],
                "url": p["website"] or p["award_url"], "location": p["location"],
                "kind": "reu", "level": "Undergraduate",
                "track": "Neuroscience & Research", "award_end": p["end"],
                "status": "Funding record; check applications",
            })
    rows.sort(key=lambda r: (r["kind"], r["host"].casefold(), r["title"].casefold()))
    return {"updated": today.isoformat(), "listings": rows,
            "directories": reu.load_directories(root / reu.CURATED_PATH),
            "nsf_updated": cache["updated"] if cache else None}


def write(root: Path, jobs: list[Job], today: date, companies: list[dict]) -> None:
    path = root / "data/opportunities.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload(root, jobs, today, companies),
                               ensure_ascii=False, separators=(",", ":")) + "\n")
