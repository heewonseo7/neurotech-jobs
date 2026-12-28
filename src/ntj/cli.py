"""Command line entry point.

    python -m ntj update            fetch everything, update data + README
    python -m ntj render            re-render README from data/jobs.json
    python -m ntj check             test every company's job board endpoint
    python -m ntj programs          audit curated summer program deadlines
    python -m ntj reu               search NSF for neuro REU sites (forced refresh)
    python -m ntj detect "Name"     guess which ATS a company uses
    python -m ntj issue job FILE    apply a 'Submit a job' issue body
    python -m ntj issue company FILE
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from datetime import date
from pathlib import Path

import yaml

from . import classify, health, issues, logos, programs, render, reu, site, state
from .fetchers import ENDPOINTS, fetch_company
from .http import FetchError, get_url, url_alive
from .models import Job

ROOT = Path(os.environ.get("NTJ_ROOT", Path.cwd()))
COMPANIES = ROOT / "companies.yaml"
JOBS = ROOT / "data" / "jobs.json"
MANUAL = ROOT / "data" / "manual_jobs.yaml"
HEALTH = ROOT / "data" / "source_health.json"


def load_companies() -> list[dict]:
    data = yaml.safe_load(COMPANIES.read_text()) or {}
    return list(data.get("companies") or [])


def fixture_getter(fixtures: Path):
    """Serve <fixtures>/<ats>_<slug>.<ext> instead of hitting the network."""
    def get(url: str, text: bool = False):
        for ats, pattern in ENDPOINTS.items():
            head, tail = (re.escape(p) for p in pattern.split("{slug}"))
            m = re.fullmatch(head + r"([^/?.]+)" + tail, url)
            if m:
                ext = {"personio": "xml", "jazzhr": "html"}.get(ats, "json")
                f = fixtures / f"{ats}_{m.group(1)}.{ext}"
                if not f.exists():
                    raise FetchError(f"no fixture {f.name}")
                return f.read_text() if text else json.loads(f.read_text())
        raise FetchError(f"no fixture for {url}")
    return get


def manual_jobs(today: date) -> list[Job]:
    out = []
    for m in issues.load_manual(MANUAL):
        if m.get("expires") and m["expires"] < today.isoformat():
            continue
        job = Job(
            company=m["company"], title=m["title"], url=m["url"],
            location=m.get("location", ""), posted_at=str(m.get("posted") or "") or None,
            source="manual",
        )
        classify.classify(job)
        # submitter's labels win over the rules
        if m.get("level"):
            job.level = m["level"]
            job.level_unspecified = False
        job.track = m.get("track") or job.track
        out.append(job)
    return out


def cmd_update(args) -> int:
    today = date.fromisoformat(args.today) if args.today else date.today()
    companies = load_companies()
    get = fixture_getter(Path(args.fixtures)) if args.fixtures else get_url

    previous = state.load(JOBS)
    records = health.load(HEALTH)
    counts = health.active_counts(previous)
    configured = {f"{c['name']}|{c.get('ats')}" for c in companies}
    records = {key: rec for key, rec in records.items() if key in configured or key in counts}
    fetched: list[Job] = []
    ok: set[str] = {"manual"}
    report = []
    for c in companies:
        if c.get("ats", "manual") == "manual":
            continue
        key = f"{c['name']}|{c['ats']}"
        try:
            jobs = fetch_company(c, get)
        except Exception as e:  # one bad board must not stop the run
            health.record(records, key, today, None, counts.get(key, 0), str(e))
            since = records[key]["error_since"]
            report.append((c["name"], c["ats"], None, f"Failing since {since} · {e}"))
            print(f"  ✗ {c['name']} ({c['ats']}): {e}", file=sys.stderr)
            continue
        for j in jobs:
            classify.classify(j)
        fetched.extend(jobs)
        complete = health.record(records, key, today, len(jobs), counts.get(key, 0),
                                 ids=[j.id for j in jobs])
        if complete:
            ok.add(key)
        report.append((c["name"], c["ats"], len(jobs),
                       "" if complete else "Large drop, awaiting confirmation"))
        print(f"  ✓ {c['name']}: {len(jobs)} jobs")

    fetched.extend(manual_jobs(today))

    merged, stats = state.merge(previous, fetched, ok, today)

    if args.check_links:
        for j in merged.values():
            if j.active and j.source == "manual" and url_alive(j.url) is False:
                j.closed_at = today.isoformat()
                stats["closed"] += 1

    state.save(JOBS, merged, today)
    health.save(HEALTH, records, today)
    update_reu(get if args.fixtures else nsf_get, today)  # the README includes it
    if not args.fixtures:
        update_programs(today)
    render.write_all(ROOT, list(merged.values()), today, companies)
    if not args.fixtures:
        try:
            domains = json.loads((ROOT / "data/opportunities.json").read_text())["logo_domains"]
            assets = logos.refresh(ROOT, list(domains.values()))
            site.write(ROOT, list(merged.values()), today, companies)
            print(f"  logos: {len(assets)} cached organization icons")
        except Exception as exc:
            print(f"  logos: cache refresh skipped ({exc})", file=sys.stderr)

    active = [j for j in merged.values() if j.active]
    older = sum(1 for j in active if not render.is_recent(j, today))
    summary = (f"new {stats['new']} · closed {stats['closed']} · "
               f"reopened {stats['reopened']} · pruned {stats['pruned']} · "
               f"open {len(active)} ({older} older than "
               f"{render.MAX_AGE_DAYS} days or undated)")
    print(summary)
    write_step_summary(report, summary)
    # Exit 0 even with failed boards: the README should still update.
    return 0


def nsf_get(url: str):
    # the one big NSF request regularly takes 10 seconds or more
    return get_url(url, timeout=90)


def update_reu(get, today: date) -> None:
    """Weekly NSF REU search. A failure keeps the previous results."""
    cache = ROOT / reu.CACHE_PATH
    try:
        data, stats = reu.refresh(cache, get, today)
        if stats:
            print(f"  reu: {len(data['sites'])} sites from {stats['awards']} NSF awards")
    except Exception as e:  # NSF being down must not stop the job update
        print(f"  ✗ NSF REU search: {e}", file=sys.stderr)
        data = reu.load_cache(cache)
    if data:
        reu.write_page(ROOT, data)


def cmd_reu(args) -> int:
    today = date.fromisoformat(args.today) if args.today else date.today()
    start = time.monotonic()
    try:
        data, stats = reu.refresh(ROOT / reu.CACHE_PATH, nsf_get, today, force=True)
    except Exception as e:
        print(f"NSF REU search failed, previous results kept: {e}", file=sys.stderr)
        return 1
    page = reu.write_page(ROOT, data)
    render.write_all(ROOT, list(state.load(JOBS).values()), today, load_companies())
    sites = reu.apply_overrides(data["sites"], ROOT / reu.OVERRIDES_PATH)
    print(f"paged through {stats['awards']} awards ({stats['pages']} pages) in "
          f"{time.monotonic() - start:.0f}s; kept {len(data['sites'])}, "
          f"showing {len(sites)} after hand fixes")
    for rank in ("strong", "related"):
        rows = [s for s in sites if s["relevance"] == rank]
        print(f"\n{rank.upper()} ({len(rows)})")
        for s in rows:
            print(f"  {s['id']} {'[bci] ' if s['bci'] else ''}{s['title']} | "
                  f"{s['host']} | {s['location']}")
    print(f"\nwrote {page.name} and README.md")
    return 0


def write_step_summary(report, summary: str) -> None:
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if not path:
        return
    lines = ["## Job list update", "", summary, "",
             "| Company | ATS | Jobs | Error |", "| --- | --- | --- | --- |"]
    for name, ats, n, err in report:
        lines.append(f"| {name} | {ats} | {'—' if n is None else n} | {err[:120]} |")
    with open(path, "a") as f:
        f.write("\n".join(lines) + "\n")


def cmd_render(args) -> int:
    today = date.fromisoformat(args.today) if args.today else date.today()
    render.write_all(ROOT, list(state.load(JOBS).values()), today, load_companies())
    return 0


def update_programs(today: date, force: bool = False) -> None:
    def fetch(url: str, text: bool = True):
        return get_url(url, retries=1, timeout=15, text=text)
    try:
        programs.refresh(ROOT, fetch, today, force)
        queue = programs.review_queue(ROOT)
        print(f"  programs: {len(programs.catalog(ROOT))} tracked; {len(queue)} need review")
        path = os.environ.get("GITHUB_STEP_SUMMARY")
        if path:
            with open(path, "a") as f:
                f.write("## Research program review queue\n\n")
                for item in queue:
                    title = item["title"].replace("\n", " ")
                    reason = item["reason"].replace("\n", " ")
                    f.write(f"- {title}: {reason} ({item['website']})\n")
    except Exception as exc:
        print(f"  ✗ program monitoring failed: {exc}", file=sys.stderr)


def cmd_programs(args) -> int:
    today = date.fromisoformat(args.today) if args.today else date.today()
    if args.refresh:
        update_programs(today, force=True)
        render.write_all(ROOT, list(state.load(JOBS).values()), today, load_companies())
    listing = programs.catalog(ROOT)
    from datetime import timedelta
    cutoff = (today - timedelta(days=30)).isoformat()
    lines = ["## Summer program maintenance", "",
             "| Program | Cycle | Deadline status | Review | Link |",
             "| --- | --- | --- | --- | --- |"]
    for p in sorted(listing, key=lambda p: reu.program_order(p, today)):
        review = "Verify dates" if not p["verified_on"] or p["verified_on"] < cutoff else "Recently reviewed"
        alive = url_alive(p["website"]) if args.check_links else None
        link = ("Broken" if alive is False else "Reachable" if alive is True else "Not verified")
        lines.append(f"| {p['title']} | {p['cycle'] or 'Unknown'} | "
                     f"{reu.program_status(p, today)} | {review} | {link} |")
    report = "\n".join(lines) + "\n"
    print(report)
    for item in programs.review_queue(ROOT):
        print(f"REVIEW: {item['title']} | {item['website']} | {item['reason']} | {item.get('deadlines', [])}")
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as f:
            f.write(report)
    return 0


def cmd_check(args) -> int:
    bad = 0
    for c in load_companies():
        if c.get("ats") == "manual":
            print(f"  · {c['name']}: manual")
            continue
        try:
            n = len(fetch_company(c, get_url))
            print(f"  ✓ {c['name']} ({c['ats']}): {n} jobs")
        except Exception as e:
            bad += 1
            print(f"  ✗ {c['name']} ({c['ats']}): {e}")
    return 1 if bad else 0


def slug_candidates(name: str) -> list[str]:
    base = re.sub(r"[^a-z0-9 ]", "", name.lower()).split()
    cands = ["".join(base), "-".join(base)]
    if len(base) > 1:
        cands.append(base[0])
    for suffix in ("inc", "corp", "labs", "neuro", "neurotech"):
        cands.append("".join(base) + suffix)
    seen, out = set(), []
    for c in cands:
        if c and c not in seen:
            seen.add(c)
            out.append(c)
    return out


def cmd_detect(args) -> int:
    if args.careers_url:
        found = issues.detect_ats_from_url(args.careers_url)
        if found:
            print(f"from URL: ats={found[0]} slug={found[1]}")
            return 0
    for slug in slug_candidates(args.name):
        for ats in ENDPOINTS:
            try:
                n = len(fetch_company({"name": args.name, "ats": ats, "slug": slug}, get_url))
            except Exception:
                continue
            print(f"found: ats={ats} slug={slug} ({n} jobs)")
            return 0
    print("not found on any supported ATS; add it with ats: manual")
    return 1


def cmd_issue(args) -> int:
    body = Path(args.body_file).read_text()
    fields = issues.parse_issue_form(body)
    today = date.today()
    try:
        if args.kind == "job":
            tracked = {j.url for j in state.load(JOBS).values()
                       if j.active and j.source != "manual"}
            job = issues.to_manual_job(fields, today, args.submitter or "")
            issues.add_manual_job(MANUAL, job, tracked)
            title = f"Add job: {job['company']} – {job['title']}"
        else:
            entry = issues.to_company(fields)
            issues.add_company(COMPANIES, entry)
            how = f"{entry['ats']}/{entry['slug']}" if entry.get("slug") else "manual"
            title = f"Add company: {entry['name']} ({how})"
    except issues.SubmissionError as e:
        _gh_output("error", str(e))
        print(f"rejected: {e}", file=sys.stderr)
        return 2
    _gh_output("pr_title", title)
    print(title)
    return 0


def _gh_output(key: str, value: str) -> None:
    path = os.environ.get("GITHUB_OUTPUT")
    if path:
        with open(path, "a") as f:
            f.write(f"{key}<<__EOF__\n{value}\n__EOF__\n")


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="ntj")
    sub = p.add_subparsers(dest="cmd", required=True)

    u = sub.add_parser("update")
    u.add_argument("--fixtures", help="read API responses from this folder")
    u.add_argument("--no-llm", action="store_true", help=argparse.SUPPRESS)  # legacy no-op
    u.add_argument("--check-links", action="store_true",
                   help="close manual jobs whose links 404")
    u.add_argument("--today", help="override the date (YYYY-MM-DD), for testing")
    u.set_defaults(fn=cmd_update)

    r = sub.add_parser("render")
    r.add_argument("--today")
    r.set_defaults(fn=cmd_render)

    sub.add_parser("check").set_defaults(fn=cmd_check)

    pr = sub.add_parser("programs")
    pr.add_argument("--today")
    pr.add_argument("--check-links", action="store_true")
    pr.add_argument("--refresh", action="store_true", help="force directory and program checks")
    pr.set_defaults(fn=cmd_programs)

    n = sub.add_parser("reu")
    n.add_argument("--today")
    n.set_defaults(fn=cmd_reu)

    d = sub.add_parser("detect")
    d.add_argument("name")
    d.add_argument("--careers-url")
    d.set_defaults(fn=cmd_detect)

    i = sub.add_parser("issue")
    i.add_argument("kind", choices=["job", "company"])
    i.add_argument("body_file")
    i.add_argument("--submitter")
    i.set_defaults(fn=cmd_issue)

    args = p.parse_args(argv)
    return args.fn(args)
