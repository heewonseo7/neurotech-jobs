"""Fetchers for public ATS job-board APIs.

Each fetcher takes a company config dict and a getter (url -> parsed JSON, or
the raw body with text=True) and returns a list of Job objects. All of these are
the public, unauthenticated pages and feeds behind the companies' own careers
pages.
"""
from __future__ import annotations

import html
import re
import json
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from typing import Any, Callable
from urllib.parse import quote, urljoin, urlsplit

from .http import FetchError, Getter
from .models import Job

ENDPOINTS = {
    "greenhouse": "https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true",
    "lever": "https://api.lever.co/v0/postings/{slug}?mode=json",
    "ashby": "https://api.ashbyhq.com/posting-api/job-board/{slug}?includeCompensation=true",
    "workable": "https://apply.workable.com/api/v1/widget/accounts/{slug}?details=true",
    "rippling": "https://api.rippling.com/platform/api/ats/v1/board/{slug}/jobs",
    "personio": "https://{slug}.jobs.personio.com/xml?language=en",
    "bamboohr": "https://{slug}.bamboohr.com/careers/list",
    "jazzhr": "https://{slug}.applytojob.com/apply",
    "polymer": "https://api.polymer.co/v1/hire/organizations/{slug}/jobs",
    "recruitee": "https://{slug}.recruitee.com/api/offers/",
}

ADP_API = ("https://workforcenow.adp.com/mascsr/default/careercenter/public/events/"
           "staffing/v1/job-requisitions?cid={cid}&ccId={cc}&lang=en_US&$top=100")
ADP_PAGE = ("https://workforcenow.adp.com/mascsr/default/mdf/recruitment/"
            "recruitment.html?cid={cid}&ccId={cc}&lang=en_US&jobId={job}")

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


def _rows(data: Any, key: str | None = None) -> list[dict]:
    """Reject API error objects and changed response shapes, not empty boards."""
    if key is not None:
        if not isinstance(data, dict) or key not in data:
            raise FetchError(f"missing board field: {key}")
        data = data[key]
    if not isinstance(data, list) or any(not isinstance(row, dict) for row in data):
        raise FetchError("invalid board response: expected a list of objects")
    return data


# --- Greenhouse ---------------------------------------------------------------
def fetch_greenhouse(company: dict, get: Getter) -> list[Job]:
    data = get(ENDPOINTS["greenhouse"].format(slug=quote(company["slug"])))
    jobs = []
    for j in _rows(data, "jobs"):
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
    for j in _rows(data):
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
    for j in _rows(data, "jobs"):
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
            remote=(j["workplaceType"] == "Remote" if j.get("workplaceType") else bool(j.get("isRemote"))),
            source="ashby",
            source_id=str(j.get("id", "")),
        ))
    return jobs


# --- Workable ------------------------------------------------------------------
def fetch_workable(company: dict, get: Getter) -> list[Job]:
    data = get(ENDPOINTS["workable"].format(slug=quote(company["slug"])))
    jobs = []
    for j in _rows(data, "jobs"):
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

    The feed has no dates or descriptions, so each job's own record is fetched.
    """
    board = ENDPOINTS["rippling"].format(slug=quote(company["slug"]))
    data = get(board)
    rows = (_rows(data) if isinstance(data, list) else
            _rows(data, "items" if isinstance(data, dict) and "items" in data else "jobs"))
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
    for jid, job in merged.items():
        d = _detail(get, f"{board}/{quote(jid)}")
        job.posted_at = to_iso_date(d.get("createdOn"))
        desc = d.get("description")
        if isinstance(desc, dict):
            desc = desc.get("role")  # skip the company boilerplate
        job.description = strip_html(desc)
    return list(merged.values())


def _detail(get: Getter, url: str) -> dict:
    """A per-job record. If it fails the job is still listed, just without it."""
    try:
        d = get(url)
    except Exception:
        return {}
    return d if isinstance(d, dict) else {}


# --- Personio -------------------------------------------------------------------
def fetch_personio(company: dict, get: Getter) -> list[Job]:
    slug = quote(company["slug"])
    root = ET.fromstring(get(ENDPOINTS["personio"].format(slug=slug), text=True).strip())
    if root.tag != "workzag-jobs":
        raise FetchError("unexpected Personio XML root")
    jobs = []
    for p in root.findall("position"):
        pid = p.findtext("id", "").strip()
        jobs.append(Job(
            company=company["name"],
            title=p.findtext("name", "").strip(),
            url=f"https://{slug}.jobs.personio.com/job/{pid}",
            location=p.findtext("office", ""),
            department=p.findtext("department", ""),
            description=strip_html(" ".join(
                v.text or "" for v in p.findall("jobDescriptions/jobDescription/value"))),
            posted_at=to_iso_date(p.findtext("createdAt")),
            source="personio",
            source_id=pid,
        ))
    return jobs


# --- BambooHR -------------------------------------------------------------------
def fetch_bamboohr(company: dict, get: Getter) -> list[Job]:
    slug = quote(company["slug"])
    data = get(ENDPOINTS["bamboohr"].format(slug=slug))
    jobs = []
    for j in _rows(data, "result"):
        jid = str(j.get("id", ""))
        page = f"https://{slug}.bamboohr.com/careers/{jid}"
        d = (_detail(get, f"{page}/detail").get("result") or {}).get("jobOpening") or {}
        loc = j.get("atsLocation") or {}
        jobs.append(Job(
            company=company["name"],
            title=(j.get("jobOpeningName") or "").strip(),
            url=page,
            location=_join(loc.get("city"), loc.get("state") or loc.get("province"),
                           loc.get("country")),
            department=j.get("departmentLabel") or "",
            description=strip_html(d.get("description")),
            posted_at=to_iso_date(d.get("datePosted")),
            remote=bool(j.get("isRemote")),
            source="bamboohr",
            source_id=jid,
        ))
    return jobs


# --- JazzHR ---------------------------------------------------------------------
_JAZZ_ROW = re.compile(
    r"list-group-item-heading['\"]>\s*<a href=['\"]([^'\"]+)['\"]>(.*?)</a>"
    r"(.*?)</ul>", re.S)
_JAZZ_LOC = re.compile(r"fa-map-marker['\"]></i>(.*?)</li>", re.S)
_LD_JSON = re.compile(r'<script type="application/ld\+json">(.*?)</script>', re.S)


def _job_posting(page: str) -> dict:
    """The schema.org JobPosting block of a job page, if it has one."""
    for block in _LD_JSON.findall(page):
        try:
            d = json.loads(block, strict=False)
        except json.JSONDecodeError:
            continue
        if isinstance(d, dict) and d.get("@type") == "JobPosting":
            return d
    return {}


def fetch_jazzhr(company: dict, get: Getter) -> list[Job]:
    board = ENDPOINTS["jazzhr"].format(slug=quote(company["slug"]))
    jobs = []
    for url, title, rest in _JAZZ_ROW.findall(get(board, text=True)):
        url = urljoin(board, url)
        loc = _JAZZ_LOC.search(rest)
        try:
            d = _job_posting(get(url, text=True))
        except Exception:
            d = {}
        jobs.append(Job(
            company=company["name"],
            title=strip_html(title),
            url=url,
            location=strip_html(loc.group(1)) if loc else "",
            description=strip_html(d.get("description")),
            posted_at=to_iso_date(d.get("datePosted")),
            source="jazzhr",
            source_id=url.rstrip("/").split("/")[-2],
        ))
    if not jobs:
        raise FetchError("no JazzHR postings parsed; board may be empty or layout changed")
    return jobs


# --- Polymer --------------------------------------------------------------------
def fetch_polymer(company: dict, get: Getter) -> list[Job]:
    board = ENDPOINTS["polymer"].format(slug=quote(company["slug"]))
    rows, page = [], 1
    while page and page <= 20:
        data = get(board if page == 1 else f"{board}?page={page}")
        rows += _rows(data, "items")
        next_page = (data.get("meta") or {}).get("next_page")
        if next_page and (not isinstance(next_page, int) or next_page <= page):
            raise FetchError("invalid Polymer pagination")
        page = next_page
    if page:
        raise FetchError("Polymer pagination limit reached; incomplete board")
    jobs = []
    for j in rows:
        d = _detail(get, f"{board}/{j.get('id')}")
        jobs.append(Job(
            company=company["name"],
            title=html.unescape(j.get("title", "")).strip(),
            url=j.get("job_post_url", ""),
            location=j.get("display_location") or "",
            department=html.unescape(j.get("job_category_name") or ""),
            description=strip_html(d.get("description")),
            posted_at=to_iso_date(j.get("published_at")),
            source="polymer",
            source_id=str(j.get("id", "")),
        ))
    return jobs


# --- Recruitee ------------------------------------------------------------------
def fetch_recruitee(company: dict, get: Getter) -> list[Job]:
    data = get(ENDPOINTS["recruitee"].format(slug=quote(company["slug"])))
    return [Job(
        company=company["name"],
        title=(j.get("title") or "").strip(),
        url=j.get("careers_url", ""),
        location=j.get("location") or "",
        department=j.get("department") or "",
        description=strip_html(f"{j.get('description') or ''} {j.get('requirements') or ''}"),
        posted_at=to_iso_date(str(j.get("published_at") or "")[:10]),
        remote=bool(j.get("remote")),
        source="recruitee",
        source_id=str(j.get("id", "")),
    ) for j in _rows(data, "offers")]


# --- ADP Workforce Now ----------------------------------------------------------
def fetch_adp(company: dict, get: Getter) -> list[Job]:
    """slug is the board's `cid`, cc_id its `ccId`, both from the careers link."""
    cid, cc = quote(company["slug"]), quote(company["cc_id"])
    data = get(ADP_API.format(cid=cid, cc=cc))
    jobs = []
    for j in _rows(data, "jobRequisitions"):
        jid = str(j.get("itemID", ""))
        locs = [((l or {}).get("nameCode") or {}).get("shortName", "").strip()
                for l in j.get("requisitionLocations") or []]
        jobs.append(Job(
            company=company["name"],
            title=(j.get("requisitionTitle") or "").strip(),
            url=ADP_PAGE.format(cid=cid, cc=cc, job=quote(jid)),
            location=" / ".join(l for l in locs if l),
            posted_at=to_iso_date(str(j.get("postDate") or "")[:10]),
            source="adp",
            source_id=jid,
        ))
    return jobs


# --- Kula -------------------------------------------------------------------------
def fetch_kula(company: dict, get: Getter) -> list[Job]:
    """For Kula boards that the company republishes as JSON on its own site.

    `feed` is that URL (Precision: /api/job-listings).
    """
    data = get(company["feed"])
    jobs = []
    for j in _rows(data, "data"):
        offices = j.get("offices") or []
        jobs.append(Job(
            company=company["name"],
            title=(j.get("title") or "").strip(),
            url=j.get("job_board_url", ""),
            location=" / ".join(
                _join(o.get("city"), o.get("state"), o.get("country")) for o in offices),
            department=(j.get("department") or {}).get("name", ""),
            posted_at=to_iso_date(j.get("posted_at")),
            remote=(j.get("workplace") == "remote"),
            source="kula",
            source_id=str(j.get("id", "")),
        ))
    return jobs


# --- Science Corp -----------------------------------------------------------------
_NEURABLE_URL = "https://www.neurable.com/careers"
_NEURABLE_ROW = re.compile(
    r'<div class="career3_title-heading">\s*<div[^>]*>([^<]+)</div>\s*'
    r'<div[^>]*>([^<]+)</div>\s*</div>\s*<a [^>]*href="(/career/[\w-]+)"')


def fetch_neurable(company: dict, get: Getter) -> list[Job]:
    page = get(_NEURABLE_URL, text=True)
    rows = _NEURABLE_ROW.findall(page)
    if not rows or len(rows) != page.count('class="career3_title-heading"'):
        raise FetchError("incomplete Neurable careers page")
    return [
        Job(company=company["name"], title=strip_html(title),
            url=urljoin(_NEURABLE_URL, path), location=strip_html(location),
            source="neurable", source_id=path.rsplit("/", 1)[-1])
        for title, location, path in rows if "talent-network" not in path
    ]


_SCIENCE_URL = "https://science.xyz/careers/open-positions/"
_SCIENCE_SECTION = re.compile(r"<article id=.*?<h3[^>]*>(.*?)</h3>(.*?)</article>", re.S)
_SCIENCE_ROW = re.compile(
    r'<a class="arrow" href="(/careers/[^"]+)".*?<h4[^>]*>(.*?)</h4>\s*'
    r'<div class="job-list__description"[^>]*>(.*?)</div>', re.S)


def fetch_science(company: dict, get: Getter) -> list[Job]:
    """Science Corp's own careers page. It publishes no posting dates."""
    page = get(_SCIENCE_URL, text=True)
    jobs = []
    for dept, body in _SCIENCE_SECTION.findall(page):
        for path, title, loc in _SCIENCE_ROW.findall(body):
            jobs.append(Job(
                company=company["name"],
                title=strip_html(title),
                url=urljoin(_SCIENCE_URL, path),
                location=strip_html(loc),
                department=strip_html(dept),
                source="science",
                source_id=path.rsplit("/", 1)[-1],
            ))
    if not jobs:
        # a redesign must not look like every role closing at once
        raise ValueError("no jobs found on the Science careers page; layout changed?")
    return jobs


FETCHERS: dict[str, Callable[[dict, Getter], list[Job]]] = {
    "greenhouse": fetch_greenhouse,
    "lever": fetch_lever,
    "ashby": fetch_ashby,
    "workable": fetch_workable,
    "rippling": fetch_rippling,
    "personio": fetch_personio,
    "bamboohr": fetch_bamboohr,
    "jazzhr": fetch_jazzhr,
    "polymer": fetch_polymer,
    "recruitee": fetch_recruitee,
    "adp": fetch_adp,
    "kula": fetch_kula,
    "science": fetch_science,
    "neurable": fetch_neurable,
}


def fetch_company(company: dict, get: Getter) -> list[Job]:
    ats = company.get("ats", "manual")
    if ats == "manual":
        return []
    if ats not in FETCHERS:
        raise ValueError(f"unknown ats '{ats}' for {company.get('name')}")
    jobs = FETCHERS[ats](company, get)
    for j in jobs:
        if not j.title or urlsplit(j.url).scheme not in {"http", "https"} or not urlsplit(j.url).netloc:
            raise FetchError("invalid posting title or URL; board may be incomplete")
    # Keep one row per source ID. Conflicting duplicate IDs indicate bad data.
    unique = {}
    for j in jobs:
        if j.id in unique and unique[j.id].url != j.url:
            raise FetchError("conflicting duplicate posting IDs")
        unique[j.id] = j
    jobs = list(unique.values())
    if company.get("only"):
        # for boards shared by several organisations
        rx = re.compile(company["only"], re.I)
        jobs = [j for j in jobs
                if rx.search(f"{j.title} | {j.department} | {j.description}")]
    return jobs
