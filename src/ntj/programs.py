"""Key-free research program discovery and deadline monitoring.

Only a source's explicitly labelled institution/deadline records are eligible
for automatic publication. General directory links and changed dates are
review candidates, never silently promoted to open applications.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import date, timedelta
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

from . import reu
from .http import FetchError, Getter

CACHE_PATH = "data/program_monitor.json"
AMGEN = "https://amgenscholars.com/us-program/"
LEADERSHIP = "https://theleadershipalliance.org/summer-research-early-identification-program"
# Officially the same application as already-curated SRTP and SSRP.
AMGEN_CURATED = {"university of california, san francisco", "stanford university"}
DIRECTORY_INTERVAL = 7
PROGRAM_INTERVAL = 1
MAX_PAGE_BYTES = 3_000_000

MONTHS = ("January February March April May June July August September October "
          "November December").split()
MONTH_RE = "|".join(m[:3] + "(?:" + m[3:] + ")?" if len(m) > 3 else m
                    for m in MONTHS)
DATE_RE = rf"(?:{MONTH_RE})\.?\s+\d{{1,2}}(?:st|nd|rd|th)?[,]?\s+20\d{{2}}|\d{{1,2}}(?:st|nd|rd|th)?\s+(?:{MONTH_RE})\.?[,]?\s+20\d{{2}}|20\d{{2}}-\d{{2}}-\d{{2}}"
DEADLINE_LABEL = (
    r"\b(?:application(?:s| portal| materials)?\s+(?:deadline(?:\s+is)?|"
    r"(?:will\s+)?clos(?:e|es|ing)(?:\s+on)?|(?:are\s+)?due(?:\s+on)?)|"
    r"(?:application\s+)?deadline(?:\s+to\s+(?:apply|submit))?(?:\s+is)?)\b"
)
DEADLINE_RX = re.compile(DEADLINE_LABEL + rf"\s*[:=–—-]?\s*(?:on\s+)?"
                         rf"(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)?"
                         rf"[,]?\s*(?P<date>{DATE_RE})", re.I)
HOST_RX = re.compile(r"\b(?:university|college|institute|medical center|caltech)\b", re.I)
NEURO_RX = re.compile(r"neuroscien|neuroengineer|neurotech|neural|brain|cogniti|BCI\b", re.I)
PROGRAM_RX = re.compile(r"summer|internship|fellowship|scholars|research program|\bREU\b", re.I)


def canonical_url(url: str, base: str = "") -> str:
    """Resolve ordinary public http(s) links; discard fragments and tracking."""
    try:
        u = urlsplit(urljoin(base, url))
        if u.scheme not in {"https", "http"} or not u.hostname or u.username or u.password:
            return ""
        query = urlencode(sorted((k, v) for k, v in parse_qsl(u.query, keep_blank_values=True)
                                 if not k.lower().startswith("utm_") and k.lower() not in
                                 {"fbclid", "gclid"}))
        return urlunsplit((u.scheme.lower(), u.netloc.lower(), u.path.rstrip("/") or "/", query, ""))
    except ValueError:
        return ""


class Page(HTMLParser):
    """Minimal visible-text parser. Links retain boundaries for directory rows."""
    SKIP = {"script", "style", "noscript", "svg", "template", "nav", "footer"}
    def __init__(self, markup: str, url: str):
        super().__init__(convert_charrefs=True)
        self.url = url
        self.parts: list[str] = []
        self.links: list[dict] = []
        self.ignore: list[str] = []
        self.anchor: dict | None = None
        self.feed(markup)
        self.close()
        self.text = " ".join(self.parts)

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.ignore.append(tag)
        if self.ignore:
            return
        if tag == "a":
            href = canonical_url(dict(attrs).get("href", ""), self.url) if dict(attrs).get("href") else ""
            self.anchor = {"url": href, "start": len(self.parts)}

    def handle_endtag(self, tag):
        if self.ignore:
            if self.ignore[-1] == tag:
                self.ignore.pop()
            return
        if tag == "a" and self.anchor is not None:
            item = self.anchor
            item["end"] = len(self.parts)
            item["title"] = " ".join(self.parts[item["start"]:item["end"]])
            if item["url"] and item["title"]:
                self.links.append(item)
            self.anchor = None

    def handle_data(self, data):
        if not self.ignore:
            text = " ".join(data.split())
            if text:
                self.parts.append(text)


def iso_date(value: str) -> str | None:
    value = re.sub(r"(\d)(st|nd|rd|th)\b", r"\1", value, flags=re.I)
    value = value.replace(",", "").replace(".", "")
    if re.fullmatch(r"20\d\d-\d\d-\d\d", value):
        try:
            return date.fromisoformat(value).isoformat()
        except ValueError:
            return None
    words = value.split()
    if len(words) != 3:
        return None
    if words[0].isdigit():
        words[0], words[1] = words[1], words[0]
    month = next((i for i, m in enumerate(MONTHS, 1)
                  if words[0].lower() in {m.lower(), m[:3].lower()}), None)
    try:
        return date(int(words[2]), month or 0, int(words[1])).isoformat()
    except ValueError:
        return None


def deadline_candidates(text: str) -> list[str]:
    """Require an explicit year and an adjacent deadline/closing label."""
    return sorted({d for match in DEADLINE_RX.finditer(text)
                   if (d := iso_date(match["date"]))})


def discover_amgen(page: Page, today: date) -> tuple[list[dict], list[dict]]:
    """Known directory layout: a host link followed by program dates/deadline.

    Reject layout changes and mixed-year dates rather than guessing cycles.
    """
    entries, review = [], []
    hosts = [a for a in page.links if HOST_RX.search(a["title"])]
    for i, a in enumerate(hosts):
        end = hosts[i + 1]["start"] if i + 1 < len(hosts) else len(page.parts)
        block = " ".join(page.parts[a["end"]:end])[:1000]
        dates = re.search(r"\bPROGRAM DATES\s*[:–—-]?\s*(.{1,220}?)\s*APPLICATION DEADLINE",
                          block, re.I)
        if not dates:
            continue
        row = {"title": "Amgen Scholars", "host": a["title"], "location": "",
               "website": a["url"], "focus": "Biomedical research (check host lab)",
               "source": "directory", "source_url": AMGEN, "verified_on": today.isoformat(),
               "opens": "", "deadline": "", "cycle": ""}
        years = set(re.findall(r"\b20\d{2}\b", dates.group(1)))
        match = re.match(rf"\s*[:–—-]?\s*(?P<date>{DATE_RE})", block[dates.end():], re.I)
        deadline = [d] if match and (d := iso_date(match["date"])) else []
        if len(years) != 1 or len(deadline) != 1:
            review.append({**row, "reason": "Ambiguous or missing cycle/deadline"})
            continue
        cycle = int(next(iter(years)))
        d = date.fromisoformat(deadline[0])
        if not (today.year - 1 <= cycle <= today.year + 2 and
                d.year in {cycle - 1, cycle} and d <= date(cycle, 6, 30)):
            review.append({**row, "reason": "Program dates and deadline disagree"})
            continue
        row.update(cycle=str(cycle), deadline=d.isoformat())
        entries.append(row)
    if not entries:
        raise FetchError("Amgen directory: no institution/deadline rows parsed")
    return entries, review


def discover_links(page: Page) -> list[dict]:
    """Relevant named program links only; don't infer institutions from nearby text."""
    seen = set()
    out = []
    for a in page.links:
        if not (NEURO_RX.search(a["title"]) and PROGRAM_RX.search(a["title"])):
            continue
        if a["url"] in seen:
            continue
        seen.add(a["url"])
        out.append({"title": a["title"], "website": a["url"],
                    "source_url": page.url, "reason": "Confirm program, cycle and eligibility"})
    return out


def load(root: Path) -> dict:
    path = root / CACHE_PATH
    if not path.exists():
        return {"programs": {}, "directories": {}}
    data = json.loads(path.read_text())
    return {"programs": data.get("programs", {}), "directories": data.get("directories", {})}


def _due(old: dict, today: date, days: int) -> bool:
    checked = old.get("last_checked")
    return not checked or (today - date.fromisoformat(checked)).days >= days


def _fetch(get: Getter, url: str) -> Page:
    markup = get(url, text=True)
    if not isinstance(markup, str) or len(markup.encode()) > MAX_PAGE_BYTES:
        raise FetchError("unexpected or oversized program page")
    page = Page(markup, url)
    if len(page.text) < 35:
        raise FetchError("no usable page text")
    return page


def _record(old: dict, today: date, page: Page) -> dict:
    # Link destinations are part of the fingerprint, even if anchor text is fixed.
    digest = hashlib.sha256(json.dumps([page.text, [(a["title"], a["url"]) for a in page.links]],
                                     ensure_ascii=False).encode()).hexdigest()
    changed = digest != old.get("digest")
    return {**old, "last_checked": today.isoformat(), "last_success": today.isoformat(),
            "digest": digest, "status": "ok",
            "last_changed": today.isoformat() if changed else old.get("last_changed")}


def refresh(root: Path, get: Getter, today: date, force: bool = False) -> dict:
    """Refresh monitored sources independently; failures preserve prior results."""
    data = load(root)
    for p in reu.load_curated(root / reu.CURATED_PATH):
        url = p["website"]
        old = data["programs"].get(url, {})
        if not force and not _due(old, today, PROGRAM_INTERVAL):
            continue
        try:
            page = _fetch(get, url)
            record = _record(old, today, page)
            if record["digest"] != old.get("digest"):
                record["deadlines"] = deadline_candidates(page.text)
            candidates = record.get("deadlines", [])
            if candidates and (len(candidates) != 1 or candidates[0] != p["deadline"]):
                record["review"] = "Deadline changed or ambiguous; check site"
            elif p["deadline"] and not candidates:
                record["review"] = "Could not confirm published deadline; check site"
            else:
                record["review"] = ""
            record.pop("error", None)
        except Exception as exc:
            record = {**old, "last_checked": today.isoformat(), "status": "error",
                      "error": str(exc)[:250]}
        data["programs"][url] = record

    for directory in reu.load_directories(root / reu.CURATED_PATH):
        url = directory["website"]
        # NSF ETAP is a portal, not a supported public HTML directory.
        if url not in {AMGEN, LEADERSHIP}:
            continue
        old = data["directories"].get(url, {})
        if not force and not _due(old, today, DIRECTORY_INTERVAL if old.get("status") == "ok" else 1):
            continue
        try:
            page = _fetch(get, url)
            record = _record(old, today, page)
            if record["digest"] != old.get("digest"):
                if url == AMGEN:
                    entries, review = discover_amgen(page, today)
                    if old.get("entries") and len(entries) + len(review) < len(old["entries"]) // 2:
                        raise FetchError("directory snapshot unexpectedly incomplete")
                    # Preserve missing host rows as unconfirmed until a maintainer
                    # reviews them, instead of silently deleting previously known programs.
                    observed = {p["host"].casefold() for p in entries}
                    for prior in old.get("entries", []):
                        if prior["host"].casefold() not in observed:
                            entries.append({**prior, "review_note": "Not confirmed in latest directory"})
                    record.update(entries=entries, candidates=review)
                else:
                    candidates = discover_links(page)
                    if not candidates and old.get("candidates"):
                        raise FetchError("directory links disappeared; review layout")
                    record.update(entries=[], candidates=candidates)
            if url == AMGEN:
                for entry in record.get("entries", []):
                    if not entry.get("review_note"):
                        entry["verified_on"] = today.isoformat()
            record.pop("error", None)
        except Exception as exc:
            record = {**old, "last_checked": today.isoformat(), "status": "error",
                      "error": str(exc)[:250]}
        data["directories"][url] = record
    path = root / CACHE_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False, sort_keys=True) + "\n")
    tmp.replace(path)
    return data


def catalog(root: Path) -> list[dict]:
    """Reviewed registry + high-confidence directory rows, deduplicated."""
    data = load(root)
    rows = reu.load_curated(root / reu.CURATED_PATH)
    seen = {canonical_url(p["website"]) for p in rows}
    for p in rows:
        rec = data["programs"].get(p["website"], {})
        if rec.get("review"):
            p["review_note"] = rec["review"]
        elif rec.get("status") == "error":
            p["review_note"] = "Source check failed; verify dates"
    for url, rec in data["directories"].items():
        for raw in rec.get("entries", []):
            p = dict(raw)
            normalized = canonical_url(p["website"])
            if normalized in seen or (url == AMGEN and p["host"].casefold() in AMGEN_CURATED):
                continue
            seen.add(normalized)
            if rec.get("status") == "error":
                p["review_note"] = "Directory check failed; verify dates"
            rows.append(p)
    return rows


def current_programs(root: Path, today: date) -> list[dict]:
    return [p for p in catalog(root)
            if reu.program_status(p, today) not in {"Deadline passed", "New cycle unverified"}]


def review_queue(root: Path) -> list[dict]:
    data = load(root)
    known = {canonical_url(p["website"]) for p in catalog(root)}
    entries = []
    for p in reu.load_curated(root / reu.CURATED_PATH):
        r = data["programs"].get(p["website"], {})
        if r.get("status") == "error" or r.get("review"):
            entries.append({"title": p["title"], "website": p["website"],
                            "reason": r.get("error") or r.get("review") or "Check updated deadline",
                            "deadlines": r.get("deadlines", [])})
    for url, record in data["directories"].items():
        if record.get("status") == "error":
            entries.append({"title": "Discovery directory", "website": url, "reason": record["error"]})
        entries.extend({**p, "reason": p["review_note"]} for p in record.get("entries", [])
                       if p.get("review_note"))
        entries.extend(p for p in record.get("candidates", [])
                       if canonical_url(p["website"]) not in known)
    return entries
