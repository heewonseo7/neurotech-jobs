"""Render README.md and EXPERIENCED.md from the job state."""
from __future__ import annotations

import re
from datetime import date, timedelta
from pathlib import Path

from . import health, programs, reu, site, state
from .classify import TRACKS, is_listed
from .models import Job

# Postings older than this are hidden from the lists (they stay in jobs.json).
MAX_AGE_DAYS = 60
SHOW_CLOSED_DAYS = 7
NEW_DAYS = 7

FLAG_EMOJI = {
    "no_sponsorship": "🛂",
    "us_citizen": "🇺🇸",
    "remote": "🏠",
    "phd": "🎓",
}

US_STATES = {
    "alabama": "AL", "alaska": "AK", "arizona": "AZ", "arkansas": "AR",
    "california": "CA", "colorado": "CO", "connecticut": "CT", "delaware": "DE",
    "florida": "FL", "georgia": "GA", "hawaii": "HI", "idaho": "ID",
    "illinois": "IL", "indiana": "IN", "iowa": "IA", "kansas": "KS",
    "kentucky": "KY", "louisiana": "LA", "maine": "ME", "maryland": "MD",
    "massachusetts": "MA", "michigan": "MI", "minnesota": "MN", "mississippi": "MS",
    "missouri": "MO", "montana": "MT", "nebraska": "NE", "nevada": "NV",
    "new hampshire": "NH", "new jersey": "NJ", "new mexico": "NM", "new york": "NY",
    "north carolina": "NC", "north dakota": "ND", "ohio": "OH", "oklahoma": "OK",
    "oregon": "OR", "pennsylvania": "PA", "rhode island": "RI",
    "south carolina": "SC", "south dakota": "SD", "tennessee": "TN", "texas": "TX",
    "utah": "UT", "vermont": "VT", "virginia": "VA", "washington": "WA",
    "west virginia": "WV", "wisconsin": "WI", "wyoming": "WY",
    "district of columbia": "DC",
}
_COUNTRY_SUFFIX = re.compile(r",?\s*(?:united states(?: of america)?|usa|us)\s*$", re.I)


def short_location(loc: str) -> str:
    """'Fremont, California, United States / Austin, Texas' -> 'Fremont, CA +1'."""
    if not loc:
        return ""
    parts = [p.strip() for p in re.split(r"\s*(?:/|;|\|)\s*", loc) if p.strip()]
    cleaned = []
    for p in parts:
        p = _COUNTRY_SUFFIX.sub("", p).strip(", ")
        bits = [b.strip() for b in p.split(",")]
        # abbreviate states but never the city ("New York, New York" -> "New York, NY")
        bits = bits[:1] + [US_STATES.get(b.lower(), b) for b in bits[1:]]
        s = ", ".join(b for b in bits if b)
        if s and s not in cleaned:
            cleaned.append(s)
    if not cleaned:
        return "USA" if loc else ""
    return cleaned[0] + (f" +{len(cleaned) - 1}" if len(cleaned) > 1 else "")


def job_date(job: Job) -> str:
    """Best guess at when a job was posted. Jobs found on a company's first
    fetch with no date from the ATS have no real date, so return ''."""
    if job.posted_at:
        return job.posted_at
    return "" if job.baseline else (job.first_seen or "")


def age(job: Job, today: date) -> str:
    d = job_date(job)
    if not d:
        return ""
    days = (today - date.fromisoformat(d)).days
    if days < 0:
        days = 0
    if days < 30:
        return f"{days}d"
    return f"{days // 30}mo"


def _esc(s: str) -> str:
    return s.replace("|", "\\|").replace("\n", " ").strip()


def is_recent(job: Job, today: date) -> bool:
    """Posted within MAX_AGE_DAYS. A job whose age we cannot know (no date from
    the source, and already open when first fetched) does not count."""
    d = job_date(job)
    return bool(d) and d >= (today - timedelta(days=MAX_AGE_DAYS)).isoformat()


def visible(jobs, today: date, include_all_for: set[str]) -> list[Job]:
    cutoff = (today - timedelta(days=SHOW_CLOSED_DAYS)).isoformat()
    out = []
    for j in jobs:
        if not is_listed(j, include_all=j.company in include_all_for):
            continue
        if j.active or (j.closed_at and j.closed_at >= cutoff):
            out.append(j)
    return out


def table(jobs: list[Job], today: date, websites: dict[str, str]) -> str:
    if not jobs:
        return "_Nothing open right now. Check back soon, or [add one](../../issues/new/choose)._\n"
    jobs = order_rows(jobs)
    lines = [
        "| Company | Role | Track | Location | Age |",
        "| --- | --- | --- | --- | --- |",
    ]
    prev = None
    for j in jobs:
        if j.company == prev:
            company = "↳"
        else:
            site = websites.get(j.company)
            company = f"**[{_esc(j.company)}]({site})**" if site else f"**{_esc(j.company)}**"
        prev = j.company
        emoji = "".join(FLAG_EMOJI[f] for f in j.flags if f in FLAG_EMOJI)
        new = "🔥 " if j.active and _is_new(j, today) else ""
        if j.active:
            role = f"{new}[{_esc(j.title)}]({j.url}) {emoji}".strip()
        else:
            role = f"🔒 ~~{_esc(j.title)}~~"
        lines.append(
            f"| {company} | {role} | {j.track} | {_esc(short_location(j.location))} "
            f"| {age(j, today)} |"
        )
    return "\n".join(lines) + "\n"


def order_rows(jobs: list[Job]) -> list[Job]:
    """Open jobs grouped by company, companies with the freshest posting first,
    newest jobs first within a company. Recently closed jobs go at the bottom."""
    out: list[Job] = []
    for active in (True, False):
        group = [j for j in jobs if j.active == active]
        by_co: dict[str, list[Job]] = {}
        for j in group:
            by_co.setdefault(j.company, []).append(j)
        for rows in by_co.values():
            rows.sort(key=lambda j: (job_date(j), j.title), reverse=True)
        cos = sorted(by_co, key=lambda c: (job_date(by_co[c][0]), c), reverse=True)
        for c in cos:
            out.extend(by_co[c])
    return out


def _is_new(j: Job, today: date) -> bool:
    d = job_date(j)
    return bool(d) and d >= (today - timedelta(days=NEW_DAYS)).isoformat()


SECTIONS = [
    ("internships", "Internships & Co-ops", {"Intern"}),
    ("new-grad", "New Grad & Entry-Level", {"Entry"}),
    ("postdoc", "Postdoc & Academic", {"Postdoc"}),
]


def research_block(root: Path, today: date | None = None) -> tuple[str, int]:
    """The README's research section and how many programs it lists.

    Includes hand-kept summer programs and the saved NSF REU search. Empty if
    neither has anything to show yet.
    """
    curated = programs.catalog(root)
    data = reu.load_cache(root / reu.CACHE_PATH)
    sites = reu.listed_sites(root, data) if data else []
    if not curated and not sites:
        return "", 0
    section = reu.render_research(data, sites, curated, today, reu.load_directories(root / reu.CURATED_PATH))
    return f'<a id="research"></a>\n\n{section}', len(curated) + len(sites)


def render_readme(jobs: list[Job], today: date, companies: list[dict],
                  template: str, research: tuple[str, int] = ("", 0)) -> str:
    websites = {c["name"]: c.get("website", "") for c in companies}
    include_all = {c["name"] for c in companies if c.get("include_all")}
    shown = visible(jobs, today, include_all)
    open_jobs = [j for j in shown if j.active]

    body = []
    toc = []
    for anchor, heading, levels in SECTIONS:
        rows = [j for j in shown if j.level in levels]
        n_open = sum(1 for j in rows if j.active)
        toc.append(f"- [{heading}](#{anchor}) ({n_open})")
        body.append(f'<a id="{anchor}"></a>\n\n## {heading}\n\n{table(rows, today, websites)}')

    experienced = [j for j in open_jobs if j.level in {"Mid", "Senior"}]
    toc.append(f"- [Experienced roles](EXPERIENCED.md) ({len(experienced)})")
    section, n_sites = research
    if section:
        toc.append(f"- [Research Opportunities](#research) ({n_sites})")

    by_track = {t: 0 for t in TRACKS}
    for j in open_jobs:
        by_track[j.track] = by_track.get(j.track, 0) + 1
    track_line = " · ".join(f"{t} {n}" for t, n in by_track.items() if n)

    n_companies = len({j.company for j in open_jobs})
    return (template
            .replace("{{UPDATED}}", today.isoformat())
            .replace("{{MAX_AGE}}", str(MAX_AGE_DAYS))
            .replace("{{COUNT}}", str(len(open_jobs)))
            .replace("{{COMPANIES}}", str(n_companies))
            .replace("{{TRACKS}}", track_line or "none yet")
            .replace("{{TOC}}", "\n".join(toc))
            .replace("{{TABLES}}", "\n".join(body))
            .replace("{{RESEARCH}}", section))


def render_experienced(jobs: list[Job], today: date, companies: list[dict]) -> str:
    websites = {c["name"]: c.get("website", "") for c in companies}
    include_all = {c["name"] for c in companies if c.get("include_all")}
    shown = [j for j in visible(jobs, today, include_all) if j.level in {"Mid", "Senior"}]
    parts = [
        "# Experienced Neurotech Roles\n",
        f"Mid-level and senior roles, grouped by track. Updated {today.isoformat()}. "
        "Internships and new grad roles are in the [README](README.md). "
        "All active listings are shown, including older and undated postings.\n",
    ]
    toc = []
    sections = []
    for t in TRACKS:
        rows = [j for j in shown if j.track == t]
        if not rows:
            continue
        anchor = re.sub(r"[^a-z0-9]+", "-", t.lower()).strip("-")
        toc.append(f"- [{t}](#{anchor}) ({sum(1 for j in rows if j.active)})")
        sections.append(f'<a id="{anchor}"></a>\n\n## {t}\n\n{table(rows, today, websites)}')
    parts.append("\n".join(toc) + "\n")
    parts.extend(sections)
    return "\n".join(parts)


def write_all(root: Path, jobs: list[Job], today: date, companies: list[dict]) -> None:
    sources = health.load(root / "data/source_health.json")
    jobs = [j for j in jobs if not health.is_stale(j, sources.get(state.source_key(j), {}), today)]
    template = (root / "templates" / "README.template.md").read_text()
    (root / "README.md").write_text(
        render_readme(jobs, today, companies, template, research_block(root, today)))
    (root / "EXPERIENCED.md").write_text(render_experienced(jobs, today, companies))
    site.write(root, jobs, today, companies)
