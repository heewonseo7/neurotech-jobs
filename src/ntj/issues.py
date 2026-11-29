"""Turn GitHub issue-form submissions into data file changes.

Issue forms render their body as:

    ### Field label

    value

    ### Next field
    ...

with "_No response_" for empty optional fields.
"""
from __future__ import annotations

import re
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import urlparse

import yaml

from .classify import LEVELS, TRACKS

MANUAL_DEFAULT_DAYS = 90

ATS_URL_PATTERNS = [
    ("greenhouse", re.compile(r"(?:boards|job-boards)(?:\.eu)?\.greenhouse\.io/(?:embed/job_board\?for=)?([\w-]+)", re.I)),
    ("lever", re.compile(r"jobs\.lever\.co/([\w-]+)", re.I)),
    ("ashby", re.compile(r"jobs\.ashbyhq\.com/([\w.-]+)", re.I)),
    ("workable", re.compile(r"apply\.workable\.com/([\w-]+)", re.I)),
    ("rippling", re.compile(r"ats\.rippling\.com/([\w-]+)", re.I)),
    ("personio", re.compile(r"//([\w-]+)\.jobs\.personio\.(?:com|de)", re.I)),
    ("bamboohr", re.compile(r"//([\w-]+)\.bamboohr\.com", re.I)),
    ("jazzhr", re.compile(r"//([\w-]+)\.applytojob\.com", re.I)),
    ("polymer", re.compile(r"jobs\.polymer\.co/([\w-]+)", re.I)),
    ("recruitee", re.compile(r"//([\w-]+)\.recruitee\.com", re.I)),
]


class SubmissionError(ValueError):
    """A submission we cannot accept. The message is shown to the submitter."""


def parse_issue_form(body: str) -> dict[str, str]:
    fields: dict[str, str] = {}
    current = None
    buf: list[str] = []
    for line in (body or "").splitlines():
        m = re.match(r"^###\s+(.+?)\s*$", line)
        if m:
            if current is not None:
                fields[current] = "\n".join(buf).strip()
            current = _norm(m.group(1))
            buf = []
        elif current is not None:
            buf.append(line)
    if current is not None:
        fields[current] = "\n".join(buf).strip()
    return {k: ("" if v == "_No response_" else v) for k, v in fields.items()}


def _norm(label: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", label.lower()).strip("_")


def _valid_url(url: str) -> bool:
    p = urlparse(url)
    return p.scheme in ("http", "https") and bool(p.netloc) and " " not in url


def detect_ats_from_url(url: str) -> tuple[str, str] | None:
    for ats, rx in ATS_URL_PATTERNS:
        m = rx.search(url or "")
        if m:
            return ats, m.group(1)
    return None


# --- jobs ------------------------------------------------------------------------
def to_manual_job(fields: dict[str, str], today: date, submitter: str = "") -> dict:
    company = fields.get("company", "").strip()
    title = fields.get("role_title", "").strip()
    url = fields.get("link_to_posting", "").strip()
    if not company or not title:
        raise SubmissionError("Company and role title are required.")
    if not _valid_url(url):
        raise SubmissionError(f"That link doesn't look like a valid URL: `{url}`")

    job = {
        "company": company,
        "title": title,
        "url": url,
        "location": fields.get("location", "").strip(),
        "posted": today.isoformat(),
    }
    level = fields.get("level", "").strip()
    if level and level != "Not sure":
        if level not in LEVELS:
            raise SubmissionError(f"Unknown level `{level}`.")
        job["level"] = level
    track = fields.get("track", "").strip()
    if track and track != "Not sure":
        if track not in TRACKS:
            raise SubmissionError(f"Unknown track `{track}`.")
        job["track"] = track

    deadline = fields.get("application_deadline_optional", "").strip()
    if deadline:
        try:
            job["expires"] = date.fromisoformat(deadline).isoformat()
        except ValueError:
            raise SubmissionError("Deadline should look like YYYY-MM-DD.")
    else:
        job["expires"] = (today + timedelta(days=MANUAL_DEFAULT_DAYS)).isoformat()
    if submitter:
        job["added_by"] = submitter
    return job


def load_manual(path: Path) -> list[dict]:
    if not path.exists():
        return []
    data = yaml.safe_load(path.read_text()) or {}
    return list(data.get("jobs") or [])


def save_manual(path: Path, jobs: list[dict]) -> None:
    header = (
        "# Jobs added by hand or through the 'Submit a job' issue form.\n"
        "# Each entry is shown until its `expires` date (default: 90 days).\n"
    )
    path.write_text(header + yaml.safe_dump({"jobs": jobs}, sort_keys=False,
                                            allow_unicode=True))


def add_manual_job(path: Path, job: dict, tracked_urls: set[str] = frozenset()) -> None:
    jobs = load_manual(path)
    if job["url"] in tracked_urls:
        raise SubmissionError("This role is already on the list (the bot picks it up "
                              "automatically from the company's job board).")
    if any(j.get("url") == job["url"] for j in jobs):
        raise SubmissionError("This role has already been submitted.")
    jobs.append(job)
    save_manual(path, jobs)


# --- companies -------------------------------------------------------------------
def to_company(fields: dict[str, str]) -> dict:
    name = fields.get("company_name", "").strip()
    careers = fields.get("careers_page", "").strip()
    if not name:
        raise SubmissionError("Company name is required.")
    if not _valid_url(careers):
        raise SubmissionError(f"That careers link doesn't look like a valid URL: `{careers}`")
    entry = {"name": name}
    found = detect_ats_from_url(careers)
    if found:
        entry["ats"], entry["slug"] = found
    else:
        entry["ats"] = "manual"
    entry["website"] = careers
    focus = fields.get("what_they_work_on", "").strip()
    if focus:
        entry["focus"] = focus[:60]
    if entry["ats"] != "manual":
        entry["verified"] = False
    return entry


def add_company(path: Path, entry: dict) -> None:
    text = path.read_text()
    data = yaml.safe_load(text) or {}
    names = {c["name"].lower() for c in data.get("companies", [])}
    if entry["name"].lower() in names:
        raise SubmissionError(f"{entry['name']} is already tracked.")
    # Append as text so the comments in companies.yaml survive.
    block = "\n" + yaml.safe_dump([entry], sort_keys=False, allow_unicode=True)
    block = "\n".join(("  " + l) if l else l for l in block.splitlines())
    path.write_text(text.rstrip("\n") + "\n" + block + "\n")
