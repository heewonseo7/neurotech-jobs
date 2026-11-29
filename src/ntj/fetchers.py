"""Fetchers for public ATS job-board APIs.

Each fetcher takes a company config dict and a getter (url -> parsed JSON)
and returns a list of Job objects. All of these endpoints are the public,
unauthenticated feeds that the companies' own career pages use.
"""
from __future__ import annotations

import html
import re
from datetime import datetime, timezone
from typing import Any, Callable
from urllib.parse import quote

from .http import Getter
from .models import Job

ENDPOINTS = {
    "greenhouse": "https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true",
    "lever": "https://api.lever.co/v0/postings/{slug}?mode=json",
    "ashby": "https://api.ashbyhq.com/posting-api/job-board/{slug}?includeCompensation=true",
    "workable": "https://apply.workable.com/api/v1/widget/accounts/{slug}?details=true",
    "rippling": "https://api.rippling.com/platform/api/ats/v1/board/{slug}/jobs",
}

_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")


def strip_html(s: str | None) -> str:
    if not s:
        return ""
    # Greenhouse double-escapes its HTML content
    s = html.unescape(html.unescape(s))
    s = _TAG_RE.sub(" ", s)
    return _WS_RE.sub(" ", s).strip()


def to_iso_date(value: Any) -> str | None:
    """Accepts ISO strings or epoch milliseconds, returns YYYY-MM-DD."""
    if value in (None, ""):
        return None
    try:
        if isinstance(value, (int, float)):
            dt = datetime.fromtimestamp(value / 1000, tz=timezone.utc)
        else:
            dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return dt.date().isoformat()
    except (ValueError, OverflowError, OSError):
        return None


def _join(*parts: Any) -> str:
    return ", ".join(str(p).strip() for p in parts if p and str(p).strip())


# --- Greenhouse ---------------------------------------------------------------
def fetch_greenhouse(company: dict, get: Getter) -> list[Job]:
    data = get(ENDPOINTS["greenhouse"].format(slug=quote(company["slug"])))
    jobs = []
    for j in data.get("jobs", []):
        depts = j.get("departments") or []
        jobs.append(Job(
            company=company["name"],
            title=j.get("title", "").strip(),
            url=j.get("absolute_url", ""),
            location=(j.get("location") or {}).get("name", ""),
            department=depts[0].get("name", "") if depts else "",
            description=strip_html(j.get("content")),
            posted_at=to_iso_date(j.get("first_published") or j.get("updated_at")),
            source="greenhouse",
            source_id=str(j.get("id", "")),
        ))
    return jobs


# --- Lever ---------------------------------------------------------------------
def fetch_lever(company: dict, get: Getter) -> list[Job]:
    data = get(ENDPOINTS["lever"].format(slug=quote(company["slug"])))
    jobs = []
    for j in data if isinstance(data, list) else []:
        cats = j.get("categories") or {}
        locs = cats.get("allLocations") or [cats.get("location")]
        jobs.append(Job(
            company=company["name"],
            title=j.get("text", "").strip(),
            url=j.get("hostedUrl", ""),
            location=" / ".join(l for l in locs if l),
            department=cats.get("team") or cats.get("department") or "",
            description=j.get("descriptionPlain") or strip_html(j.get("description")),
            posted_at=to_iso_date(j.get("createdAt")),
            remote=(j.get("workplaceType") == "remote"),
            source="lever",
            source_id=str(j.get("id", "")),
        ))
    return jobs


# --- Ashby ---------------------------------------------------------------------
def fetch_ashby(company: dict, get: Getter) -> list[Job]:
    data = get(ENDPOINTS["ashby"].format(slug=quote(company["slug"])))
    jobs = []
    for j in data.get("jobs", []):
        if j.get("isListed") is False:
            continue
        locs = [j.get("location")] + [
            (s or {}).get("location") for s in j.get("secondaryLocations") or []
        ]
        jobs.append(Job(
            company=company["name"],
            title=j.get("title", "").strip(),
            url=j.get("jobUrl") or j.get("applyUrl", ""),
            location=" / ".join(l for l in locs if l),
            department=j.get("team") or j.get("department") or "",
            description=j.get("descriptionPlain") or strip_html(j.get("descriptionHtml")),
            posted_at=to_iso_date(j.get("publishedAt")),
            remote=bool(j.get("isRemote")) or j.get("workplaceType") == "Remote",
            source="ashby",
            source_id=str(j.get("id", "")),
        ))
    return jobs


# --- Workable ------------------------------------------------------------------
def fetch_workable(company: dict, get: Getter) -> list[Job]:
    data = get(ENDPOINTS["workable"].format(slug=quote(company["slug"])))
    jobs = []
    for j in data.get("jobs", []):
        locs = j.get("locations") or []
        if locs:
            location = " / ".join(
                _join(l.get("city"), l.get("region"), l.get("country")) for l in locs
            )
        else:
            location = _join(j.get("city"), j.get("state"), j.get("country"))
        jobs.append(Job(
            company=company["name"],
            title=j.get("title", "").strip(),
            url=j.get("url") or j.get("shortlink") or j.get("application_url", ""),
            location=location,
            department=j.get("department") or "",
            description=strip_html(j.get("description")),
            posted_at=to_iso_date(j.get("published_on") or j.get("created_at")),
            remote=bool(j.get("telecommuting")),
            source="workable",
            source_id=str(j.get("shortcode") or j.get("id", "")),
        ))
    return jobs


# --- Rippling ------------------------------------------------------------------
def fetch_rippling(company: dict, get: Getter) -> list[Job]:
    """Rippling's board feed lists one row per job x location, so merge by id.

    The feed has no descriptions, so classification relies on titles only.
    """
    data = get(ENDPOINTS["rippling"].format(slug=quote(company["slug"])))
    rows = data if isinstance(data, list) else data.get("items") or data.get("jobs") or []
    merged: dict[str, Job] = {}
    for j in rows:
        jid = str(j.get("uuid") or j.get("id") or j.get("url", ""))
        loc = j.get("workLocation") or {}
        loc_name = loc.get("label") if isinstance(loc, dict) else str(loc)
        dept = j.get("department") or {}
        dept_name = dept.get("label") if isinstance(dept, dict) else str(dept or "")
        if jid in merged:
            if loc_name and loc_name not in merged[jid].location:
                merged[jid].location += f" / {loc_name}"
            continue
        merged[jid] = Job(
            company=company["name"],
            title=(j.get("name") or j.get("title") or "").strip(),
            url=j.get("url") or f"https://ats.rippling.com/{company['slug']}/jobs/{jid}",
            location=loc_name or "",
            department=dept_name or "",
            source="rippling",
            source_id=jid,
        )
    return list(merged.values())


FETCHERS: dict[str, Callable[[dict, Getter], list[Job]]] = {
    "greenhouse": fetch_greenhouse,
    "lever": fetch_lever,
    "ashby": fetch_ashby,
    "workable": fetch_workable,
    "rippling": fetch_rippling,
}


def fetch_company(company: dict, get: Getter) -> list[Job]:
    ats = company.get("ats", "manual")
    if ats == "manual":
        return []
    if ats not in FETCHERS:
        raise ValueError(f"unknown ats '{ats}' for {company.get('name')}")
    return [j for j in FETCHERS[ats](company, get) if j.title and j.url]
