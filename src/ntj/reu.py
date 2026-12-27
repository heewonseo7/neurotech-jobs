"""Find active NSF REU sites in neuroscience, neuroengineering and BCIs.

NSF's keyword search ORs terms together and sorts by date, so it cannot filter
by topic. We ask it only for the exact phrase "REU Site", page through every
unexpired award, and do the neuro filtering here.

API docs: https://resources.research.gov/common/webapi/awardapisearch-v1.htm
"""
from __future__ import annotations

import html
import json
import os
import re
import time
from datetime import date, datetime
from pathlib import Path
from urllib.parse import quote, urlencode, urlparse

import yaml

from .http import Getter

API_URL = "https://api.nsf.gov/services/v1/awards.json"
AWARD_URL = "https://www.nsf.gov/awardsearch/showAward?AWD_ID={}"
PRINT_FIELDS = ("id,title,awardeeName,awardeeCity,awardeeStateCode,startDate,expDate,"
                "abstractText,piFirstName,piLastName,fundProgramName")
# One request holds every REU award. The documented maximum is 25, but paging at
# that size repeats some awards and silently skips others (the order is unstable).
PAGE_SIZE = 3000
MAX_PAGES = 200
DELAY = 0.3           # seconds between requests
MAX_AGE_DAYS = 7      # how long the cache is good for
ABSTRACT_HITS = 3     # neuro matches needed when the title has none

CACHE_PATH = "data/nsf_reu_sites.json"
CURATED_PATH = "data/summer_programs.yaml"     # optional
OVERRIDES_PATH = "data/nsf_reu_overrides.yaml"  # optional hand fixes
SHARED_PAGE = "SUMMER_RESEARCH.md"             # appended to if it exists
OWN_PAGE = "NSF_REU.md"
START_MARK, END_MARK = "<!-- nsf-reu:start -->", "<!-- nsf-reu:end -->"

# "neural" counts only with one of these after it, so "neural networks" (ML)
# never does on its own.
_NEURAL = (r"neural[\s-]+(?:engineering|interfaces?|circuit(?:s|ry)?|systems?|coding|"
           r"record(?:ing)?s?|signals?|activity|prosthe\w*|implants?|stimulation|"
           r"tissues?|cells?|data|sciences?)")
# Not neuroscience: neuromorphic / brain-inspired computing, neurodiversity, and
# the fungus Neurospora.
NEURO_RX = re.compile(
    r"\b(?:neuro(?!-?(?:morphic|spora|divers|diverg))\w*|brains?(?![\s-]inspired)|"
    r"nervous[\s-]systems?|cognition|cognitive[\s-]sciences?|electrophysiolog\w*|"
    r"electroencephalogra\w*|EEG|fMRI|BCIs?|" + _NEURAL + r")\b", re.I)
# "Departments of Biology, Neurosciences, or ..." names who takes part, not a topic
_DEPT_LIST_RX = re.compile(
    r"\b[Dd]epartments of [A-Z][\w&]*(?:(?:,? (?:and |or )?| )[A-Z][\w&]*)*")
BCI_RX = re.compile(
    r"\b(?:brain[\s-](?:computer|machine)|BCIs?|neural[\s-]interfaces?|neuroprosthe\w*|"
    r"neuro-?technolog\w*|neuro-?engineering|neural[\s-]engineering|neuro-?modulat\w*|"
    r"implant\w*)\b", re.I)

_REU_RX = re.compile(r"\bREU\b", re.I)
# "REU Site:", "Collaborative Research: REU Site:", "REU Site in ..." and so on
_PREFIX_RX = re.compile(
    r"^\s*(?:(?:collaborative research|research infrastructure|center|renewal)\s*:\s*|"
    r"nsf\s+)*reu[\s-]+sites?(?:\s+renewal)?(?:\s*[:,\-–—]\s*|\s+)(?-i:(?:in|for)\s+)?",
    re.I)
_URL_RX = re.compile(r"(?:https?://|\bwww\.)[^\s<>\"'()\[\]{}]+", re.I)
_SMALL_WORDS = {"a", "an", "and", "at", "by", "for", "in", "of", "on", "or", "the", "to"}


# --- search -------------------------------------------------------------------
def page_url(today: date, offset: int) -> str:
    params = {
        "keyword": '"REU Site"',
        "expDateStart": today.strftime("%m/%d/%Y"),
        "printFields": PRINT_FIELDS,
        "rpp": PAGE_SIZE,
        "offset": offset,          # counts from 0; starting at 1 skips an award
    }
    return f"{API_URL}?{urlencode(params)}"


def fetch_awards(get: Getter, today: date, sleep=time.sleep) -> tuple[list[dict], int]:
    """Every unexpired "REU Site" award, and the number of pages read.

    Raises if a page fails or if we end up with fewer distinct awards than NSF
    says there are, so a partial result is never returned.
    """
    awards: dict[str, dict] = {}
    offset = 0
    for page in range(MAX_PAGES):
        if page:
            sleep(DELAY)
        data = get(page_url(today, offset))
        response = data.get("response") if isinstance(data, dict) else None
        response = response if isinstance(response, dict) else {}
        rows = response.get("award")
        if not isinstance(rows, list) or response.get("serviceNotification"):
            note = response.get("serviceNotification") or "no award list"
            raise RuntimeError(f"NSF API error on page {page + 1}: {note}")
        try:
            total = int(response["metadata"]["totalCount"])
        except (KeyError, TypeError, ValueError):
            raise RuntimeError("NSF API sent no totalCount, cannot tell if results "
                               "are complete") from None
        awards.update((str(a.get("id")), a) for a in rows)
        offset += len(rows)
        if offset >= total or not rows:
            break
    else:
        raise RuntimeError(f"more results after {MAX_PAGES} pages; not saving a partial list")
    if not awards or len(awards) < total:
        raise RuntimeError(f"incomplete NSF results: {len(awards)} of {total} awards")
    return list(awards.values()), page + 1


# --- filtering and cleaning ---------------------------------------------------
def _text(s: object) -> str:
    s = html.unescape(str(s or ""))
    s = re.sub(r"<[^>]*>", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def relevance(title: str, abstract: str) -> str | None:
    if NEURO_RX.search(title):
        return "strong"
    if len(NEURO_RX.findall(_DEPT_LIST_RX.sub(" ", abstract))) >= ABSTRACT_HITS:
        return "related"
    return None


def _title_word(word: str, first: bool) -> str:
    low = word.lower()
    if low in _SMALL_WORDS and not first:
        return low
    if "&" in word:                       # A&M
        return word
    # capitalise each part of hyphenated, slashed or bracketed words
    return re.sub(r"[^\-/(.]+", lambda m: m.group(0).capitalize(), word)


def fix_case(name: str) -> str:
    """Title-case ALL CAPS names only, so acronyms like CUNY survive elsewhere."""
    name = _text(name)
    if name.isupper():
        name = " ".join(_title_word(w, i == 0) for i, w in enumerate(name.split(" ")))
    m = re.match(r"^(.*?),\s*the$", name, re.I)
    return f"The {m.group(1)}" if m else name


def find_website(abstract: str) -> str:
    for url in _URL_RX.findall(abstract):
        url = url.rstrip(".,;:!?")
        if not url.lower().startswith("http"):
            url = "https://" + url
        host = (urlparse(url).hostname or "").lower()
        # nsfetap.org is NSF's application portal under another name
        if "." in host and not any(host == d or host.endswith("." + d)
                                   for d in ("nsf.gov", "nsfetap.org")):
            return url
    return ""


def _iso(value: object) -> str:
    try:
        return datetime.strptime(str(value), "%m/%d/%Y").date().isoformat()
    except ValueError:
        return ""


def to_site(award: dict) -> dict | None:
    """The cleaned record, or None if this is not a neuro-related REU."""
    title = _text(award.get("title"))
    abstract = _text(award.get("abstractText"))
    aid = str(award.get("id") or "")
    if not aid or not _REU_RX.search(title):
        return None
    short = _PREFIX_RX.sub("", title)
    rank = relevance(short, abstract)
    if not rank:
        return None
    city = fix_case(award.get("awardeeCity", ""))
    state = _text(award.get("awardeeStateCode"))
    pi = " ".join(_text(award.get(k)) for k in ("piFirstName", "piLastName"))
    return {
        "id": aid,
        "title": short,
        "host": fix_case(award.get("awardeeName", "")),
        "location": ", ".join(p for p in (city, state) if p),
        "start": _iso(award.get("startDate")),
        "end": _iso(award.get("expDate")),
        "pi": pi.strip(),
        "website": find_website(abstract),
        "award_url": AWARD_URL.format(quote(aid)),
        "relevance": rank,
        "bci": bool(BCI_RX.search(f"{short} {abstract}")),
    }


def filter_sites(awards: list[dict]) -> list[dict]:
    sites = {}
    for a in awards:
        s = to_site(a)
        if s:
            sites[s["id"]] = s
    return sorted(sites.values(), key=_order)


def _order(s: dict) -> tuple:
    return (s["relevance"] != "strong", not s["bci"], s["host"].lower(), s["title"].lower())


# --- cache --------------------------------------------------------------------
def load_cache(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text())
        date.fromisoformat(data["updated"])
        return data if isinstance(data["sites"], list) else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def refresh(path: Path, get: Getter, today: date, force: bool = False,
            sleep=time.sleep) -> tuple[dict, dict | None]:
    """Return (cache, stats). stats is None when the cache was still fresh.

    Errors propagate and leave the file on disk untouched.
    """
    cached = load_cache(path)
    if cached and not force:
        if (today - date.fromisoformat(cached["updated"])).days <= MAX_AGE_DAYS:
            return cached, None
    awards, pages = fetch_awards(get, today, sleep)
    data = {"updated": today.isoformat(), "sites": filter_sites(awards)}
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n")
    os.replace(tmp, path)       # never leaves a half-written cache
    return data, {"awards": len(awards), "pages": pages}


# --- output -------------------------------------------------------------------
def curated_ids(path: Path) -> set[str]:
    """Award ids already listed by hand (`nsf_award:` in the curated file)."""
    if not path.exists():
        return set()
    found: set[str] = set()

    def walk(node):
        if isinstance(node, dict):
            if node.get("nsf_award"):
                found.add(str(node["nsf_award"]))
            node = list(node.values())
        if isinstance(node, list):
            for child in node:
                walk(child)

    walk(yaml.safe_load(path.read_text()))
    return found


def load_curated(path: Path) -> list[dict]:
    """Hand-kept programs from summer_programs.yaml (empty if missing)."""
    if not path.exists():
        return []
    data = yaml.safe_load(path.read_text()) or {}
    out = []
    for p in data.get("programs") or []:
        if not isinstance(p, dict):
            continue
        title = str(p.get("title") or p.get("name") or "").strip()
        website = str(p.get("website") or "").strip()
        if not title or not website:
            continue
        out.append({
            "title": title,
            "host": str(p.get("host") or "").strip(),
            "location": str(p.get("location") or "").strip(),
            "website": website,
            "deadline": str(p.get("deadline") or "").strip(),
            "opens": str(p.get("opens") or "").strip(),
            "cycle": str(p.get("cycle") or "").strip(),
            "focus": str(p.get("focus") or "").strip(),
            "verified_on": str(p.get("verified_on") or "").strip(),
        })
    return out


def _format_deadline(iso: str) -> str:
    try:
        d = date.fromisoformat(iso)
    except ValueError:
        return iso
    return f"{d.strftime('%b')} {d.day}, {d.year}"


def program_status(program: dict, today: date) -> str:
    """Never assume a recurring program is accepting applications."""
    if program.get("cycle") and int(program["cycle"]) < today.year:
        return "New cycle unverified"
    if program.get("review_note"):
        return program["review_note"]
    deadline = program.get("deadline")
    if deadline and deadline < today.isoformat():
        return "Deadline passed"
    if program.get("opens") and program["opens"] > today.isoformat():
        return "Upcoming"
    if deadline:
        return "Directory deadline; check host" if program.get("source") == "directory" else "Deadline listed"
    return "Check website"


def program_order(program: dict, today: date) -> tuple:
    return (program_status(program, today) in {"Deadline passed", "New cycle unverified"},
            not bool(program.get("deadline")), program.get("deadline") or "",
            program["host"], program["title"])


def load_directories(path: Path) -> list[dict]:
    if not path.exists():
        return []
    data = yaml.safe_load(path.read_text()) or {}
    return [{"title": str(p["title"]), "website": str(p["website"])}
            for p in data.get("directories", [])]


def _curated_table(programs: list[dict], today: date) -> str:
    lines = ["| Program | Host | Deadline | Status |", "| --- | --- | --- | --- |"]
    for p in sorted(programs, key=lambda p: program_order(p, today)):
        name = _cell(p["title"]).replace("[", "\\[").replace("]", "\\]")
        host = _cell(p["host"]) or "—"
        if p["location"]:
            host += f"<br><sub>{_cell(p['location'])}</sub>"
        deadline = _format_deadline(p["deadline"]) if p["deadline"] else "—"
        lines.append(f"| [{name}]({_link(p['website'])}) | {host} | {deadline} | {program_status(p, today)} |")
    return "\n".join(lines) + "\n"


def apply_overrides(sites: list[dict], path: Path) -> list[dict]:
    """The sites with the hand fixes in the overrides file applied.

    The cache keeps what NSF said; fixes are applied on the way out, so they
    survive every refresh.
    """
    if not path.exists():
        return sites
    fixes = yaml.safe_load(path.read_text()) or {}
    exclude = {str(k) for k in fixes.get("exclude") or {}}
    hosts = fixes.get("hosts") or {}
    locations = fixes.get("locations") or {}
    per_site = {str(k): v or {} for k, v in (fixes.get("sites") or {}).items()}
    out = []
    for s in sites:
        if s["id"] in exclude:
            continue
        s = dict(s)
        s["host"] = hosts.get(s["host"], s["host"])
        s["location"] = locations.get(s["location"], s["location"])
        s.update({k: v for k, v in per_site.get(s["id"], {}).items()
                  if k in ("title", "website") and v})
        out.append(s)
    return sorted(out, key=_order)


def _cell(s: str) -> str:
    return s.replace("|", "\\|").replace("\n", " ").strip()


def _link(url: str) -> str:
    return url.replace("|", "%7C").replace(" ", "%20")


def _table(sites: list[dict]) -> str:
    if not sites:
        return "_None found._\n"
    lines = ["| Site | Host | Funded | Award |", "| --- | --- | --- | --- |"]
    for s in sites:
        name = _cell(s["title"]).replace("[", "\\[").replace("]", "\\]")
        mark = "🧠 " if s["bci"] else ""
        host = _cell(s["host"])
        if s["location"]:
            host += f"<br><sub>{_cell(s['location'])}</sub>"
        years = "–".join(d[:4] for d in (s["start"], s["end"]) if d)
        lines.append(f"| {mark}[{name}]({_link(s['website'] or s['award_url'])}) "
                     f"| {host} | {years} | [{s['id']}]({s['award_url']}) |")
    return "\n".join(lines) + "\n"


def listed_sites(root: Path, data: dict) -> list[dict]:
    """The sites to publish: hand fixes applied, curated duplicates left out."""
    skip = curated_ids(root / CURATED_PATH)
    return [s for s in apply_overrides(data["sites"], root / OVERRIDES_PATH)
            if s["id"] not in skip]


def render_section(data: dict, sites: list[dict],
                   title: str = "Auto-discovered NSF REU Sites") -> str:
    parts = [
        f"## {title}\n",
        "Found automatically by searching the NSF Award Search API for active "
        "\"REU Site\" awards and keeping those about neuroscience, neuroengineering "
        f"or brain-computer interfaces. Last searched {data['updated']}. Most NSF "
        "REUs require U.S. citizenship or permanent residency. The years show when "
        "an award is funded, **not** application deadlines, so check each site. "
        "🧠 marks sites that mention BCIs or neurotechnology.\n",
    ]
    for rank, heading in (("strong", "Strong match"), ("related", "Related")):
        rows = [s for s in sites if s["relevance"] == rank]
        parts.append(f"### {heading}\n\n{_table(rows)}")
    return "\n".join(parts)


def render_research(data: dict | None, sites: list[dict],
                    curated: list[dict], today: date | None = None,
                    directories: list[dict] | None = None) -> str:
    """Full README research section: curated programs plus NSF REU sites."""
    today = today or date.today()
    parts = ["## Research Opportunities\n"]
    if curated:
        parts.append("### Summer programs\n")
        parts.append(
            "Curated and directory-discovered undergraduate research programs in neuroscience and "
            "related biomedical fields. Check each site for eligibility and "
            "deadlines. Dates are for the stated cycle; a listed deadline is not confirmation that applications are open.\n"
        )
        parts.append(_curated_table(curated, today))
    if directories:
        parts.append("### More program directories\n")
        parts.extend(f"- [{_cell(p['title'])}]({_link(p['website'])})" for p in directories)
        parts.append("")
    if data is not None and sites:
        heading = "### NSF REU Sites\n" if curated else ""
        intro = (
            "Found automatically by searching the NSF Award Search API for active "
            "\"REU Site\" awards and keeping those about neuroscience, neuroengineering "
            f"or brain-computer interfaces. Last searched {data['updated']}. Most NSF "
            "REUs require U.S. citizenship or permanent residency. The years show when "
            "an award is funded, **not** application deadlines, so check each site. "
            "🧠 marks sites that mention BCIs or neurotechnology.\n"
        )
        if heading:
            parts.append(heading)
        parts.append(intro)
        for rank, label in (("strong", "Strong match"), ("related", "Related")):
            rows = [s for s in sites if s["relevance"] == rank]
            level = "####" if curated else "###"
            parts.append(f"{level} {label}\n\n{_table(rows)}")
    return "\n".join(parts)


def write_page(root: Path, data: dict) -> Path:
    section = render_section(data, listed_sites(root, data))
    block = f"{START_MARK}\n{section}{END_MARK}\n"
    shared = root / SHARED_PAGE
    if not shared.exists():
        path = root / OWN_PAGE
        path.write_text(f"# Neuro Summer Research (NSF REU)\n\n{block}")
        return path
    text = shared.read_text()
    old = re.compile(re.escape(START_MARK) + r".*?" + re.escape(END_MARK) + r"\n?", re.S)
    if old.search(text):
        text = old.sub(lambda _: block, text)
    else:
        text = f"{text.rstrip()}\n\n{block}"
    shared.write_text(text)
    return shared
