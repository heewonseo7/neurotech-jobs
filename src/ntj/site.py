"""Generate a compact, public data feed for the static job board."""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

from . import classify, health, logos, programs, reu, state
from .locations import compact_locations
from .models import Job


# Shared job boards, sponsors and award registries are not the employer.
_ATS_DOMAINS = {
    "greenhouse.io", "lever.co", "ashbyhq.com", "personio.com", "workable.com",
    "rippling.com", "bamboohr.com", "applytojob.com", "polymer.co",
    "recruitee.com", "adp.com", "jazzhr.com", "kula.ai",
}
_RESEARCH_DOMAINS = {
    "California Institute of Technology": "caltech.edu",
    "Columbia University": "columbia.edu",
    "Duke University": "duke.edu",
    "Emory University": "emory.edu",
    "Gallaudet University": "gallaudet.edu",
    "Harvard University": "harvard.edu",
    "Johns Hopkins University": "jhu.edu",
    "University of California, Berkeley": "berkeley.edu",
    "University of California, Irvine": "uci.edu",
    "University of California, Los Angeles": "ucla.edu",
    "University of Michigan": "umich.edu",
    "University of Missouri": "missouri.edu",
    "University of North Carolina at Chapel Hill": "unc.edu",
    "UT Southwestern Medical Center": "utsouthwestern.edu",
    "Washington University in St. Louis": "wustl.edu",
    "Yale University": "yale.edu",
    "EPFL": "epfl.ch",
    "The Leadership Alliance": "theleadershipalliance.org",
    "University College London": "ucl.ac.uk",
}


def _hostname(url: str) -> str:
    try:
        return (urlsplit(url).hostname or "").removeprefix("www.")
    except ValueError:
        return ""


def logo_domains(companies: list[dict], rows: list[dict]) -> dict[str, str]:
    """Resolve icons only from organization domains, never application hosts."""
    domains = {}
    for company in companies:
        domain = company.get("logo_domain") or _hostname(company.get("website") or "")
        if domain and not any(domain == ats or domain.endswith("." + ats) for ats in _ATS_DOMAINS):
            domains[company["name"]] = domain

    for row in rows:
        if row["kind"] == "job":
            continue
        host = row["host"]
        domain = _RESEARCH_DOMAINS.get(host)
        if not domain:
            website = _hostname(row["url"])
            # An institutional subdomain normally shares the university's mark.
            if website.endswith(".edu"):
                domain = ".".join(website.split(".")[-2:])
            elif website in {"hhmi.org", "salk.edu", "cshl.edu", "nih.gov"} or website.endswith(".nih.gov"):
                domain = "nih.gov" if website.endswith(".nih.gov") else website
        if domain:
            domains.setdefault(host, domain)
    return dict(sorted(domains.items()))


def payload(root: Path, jobs: list[Job], today: date, companies: list[dict]) -> dict:
    include_all = {c["name"] for c in companies if c.get("include_all")}
    sources = health.load(root / "data/source_health.json")
    rows = []
    for job in jobs:
        if not job.active or not classify.is_listed(job, job.company in include_all):
            continue
        record = sources.get(state.source_key(job), {})
        if health.is_stale(job, record, today):
            continue
        short = " · ".join(compact_locations(job.location))
        rows.append({
            "id": job.id, "title": job.title, "host": job.company, "url": job.url,
            "location": job.location, "kind": "job", "level": job.level,
            **({"location_short": short} if short != job.location else {}),
            **({"level_unspecified": True} if job.level_unspecified else {}),
            **({"baseline": True} if job.baseline and not job.posted_at else {}),
            "track": job.track, "flags": job.flags, "posted": job.posted_at,
            "first_seen": job.first_seen, "last_seen": job.last_seen,
            "source_status": record.get("status", "unreported"),
        })
    curated = programs.current_programs(root, today)
    cache = reu.load_cache(root / reu.CACHE_PATH)
    for p in curated:
        rows.append({
            "title": p["title"], "host": p["host"], "url": p["website"],
            "location": p["location"], "kind": "program", "level": "Undergraduate",
            "track": p["focus"] or "Neuroscience & Research",
            "deadline": p["deadline"], "cycle": p["cycle"],
            "status": reu.program_status(p, today), "verified_on": p["verified_on"],
            "review_note": p.get("review_note"),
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
    domains = logo_domains(companies, rows)
    return {"updated": today.isoformat(), "listings": rows,
            "logo_domains": domains,
            "logo_assets": logos.cached_assets(root, list(domains.values())),
            "directories": reu.load_directories(root / reu.CURATED_PATH),
            "nsf_updated": cache["updated"] if cache else None}


def write(root: Path, jobs: list[Job], today: date, companies: list[dict]) -> None:
    path = root / "data/opportunities.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload(root, jobs, today, companies),
                               ensure_ascii=False, separators=(",", ":")) + "\n")
