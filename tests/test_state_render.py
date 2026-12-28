import json
from datetime import date
from pathlib import Path

from ntj import render, state
from ntj.classify import classify
from ntj.models import Job

TEMPLATE = (Path(__file__).parents[1] / "templates" / "README.template.md").read_text()


def mk(title, company="Acme", sid="1", source="greenhouse", **kw):
    return classify(Job(company=company, title=title, url=f"https://x/{sid}",
                        source=source, source_id=sid, **kw))


def test_merge_lifecycle(tmp_path):
    d1, d2, d3 = date(2026, 11, 1), date(2026, 11, 2), date(2026, 11, 3)
    ok = {"Acme|greenhouse"}
    s, st = state.merge({}, [mk("A", sid="1"), mk("B", sid="2")], ok, d1)
    assert st["new"] == 2

    # B disappears -> closed. A keeps its first_seen.
    s, st = state.merge(s, [mk("A", sid="1")], ok, d2)
    a = next(j for j in s.values() if j.title == "A")
    b = next(j for j in s.values() if j.title == "B")
    assert st["closed"] == 1 and b.closed_at == "2026-11-02"
    assert a.first_seen == "2026-11-01" and a.last_seen == "2026-11-02"

    # B comes back -> reopened
    s, st = state.merge(s, [mk("A", sid="1"), mk("B", sid="2")], ok, d3)
    assert st["reopened"] == 1
    assert all(j.active for j in s.values())

    # roundtrip through disk
    p = tmp_path / "jobs.json"
    state.save(p, s, d3)
    assert {j.id for j in state.load(p).values()} == set(s)


def test_undated_jobs_on_first_fetch_are_not_new():
    ok = {"Acme|rippling"}
    s, _ = state.merge({}, [mk("Old", sid="1", source="rippling")], ok, date(2026, 11, 1))
    old = next(iter(s.values()))
    assert old.baseline and render.job_date(old) == ""
    # a job that shows up on a later run really is new
    s, _ = state.merge(s, [mk("Old", sid="1", source="rippling"),
                           mk("Fresh", sid="2", source="rippling")], ok, date(2026, 11, 5))
    fresh = next(j for j in s.values() if j.title == "Fresh")
    assert not fresh.baseline and render._is_new(fresh, date(2026, 11, 6))
    assert not render._is_new(next(j for j in s.values() if j.title == "Old"), date(2026, 11, 6))


def test_failed_fetch_does_not_close_jobs():
    s, _ = state.merge({}, [mk("A")], {"Acme|greenhouse"}, date(2026, 11, 1))
    # Acme's fetch failed today, so it is not in ok_sources
    s, st = state.merge(s, [], {"manual"}, date(2026, 11, 2))
    assert st["closed"] == 0 and all(j.active for j in s.values())


def test_prune_old_closed():
    s, _ = state.merge({}, [mk("A")], {"Acme|greenhouse"}, date(2026, 1, 1))
    s, _ = state.merge(s, [], {"Acme|greenhouse"}, date(2026, 1, 2))
    s, st = state.merge(s, [], {"Acme|greenhouse"}, date(2026, 6, 1))
    assert st["pruned"] == 1 and not s


def test_short_location():
    f = render.short_location
    assert f("Fremont, California, United States") == "Fremont, CA"
    assert f("Fremont, California, United States; Austin, Texas, United States") == "Fremont, CA +1"
    assert f("San Francisco, CA / Remote") == "San Francisco, CA +1"
    assert f("London, United Kingdom") == "London, United Kingdom"
    assert f("New York, New York, United States") == "New York, NY"
    assert f("") == ""


def test_render_sections_and_flags():
    today = date(2026, 11, 28)
    jobs = [
        mk("Software Engineer Intern", sid="1", posted_at="2026-11-25", first_seen="2026-11-25"),
        mk("New Grad ML Engineer", sid="2", posted_at="2026-10-01", first_seen="2026-10-01",
           description="We are unable to sponsor visas."),
        mk("Senior Firmware Engineer", sid="3", posted_at="2026-11-01"),
        mk("Controller", sid="4"),
        mk("Data Intern", company="Beta", sid="5", posted_at="2026-11-20"),
    ]
    closed = mk("Old Intern Role", sid="6", posted_at="2026-11-01")
    closed.closed_at = "2026-11-26"
    jobs.append(closed)
    companies = [{"name": "Acme", "website": "https://acme.test"}, {"name": "Beta"}]

    out = render.render_readme(jobs, today, companies, TEMPLATE)
    assert "{{" not in out
    intern = out.split("## Internships")[1].split("## New Grad")[0]
    assert "🔥 [Software Engineer Intern]" in intern
    assert "**[Acme](https://acme.test)**" in intern
    assert "🔒 ~~Old Intern Role~~" in intern
    # closed rows sort to the bottom
    assert intern.index("Data Intern") < intern.index("Old Intern Role")
    newgrad = out.split("## New Grad")[1].split("## Postdoc")[0]
    assert "🛂" in newgrad and "🔥" not in newgrad
    assert "Controller" not in out  # business roles hidden by default
    assert "Experienced roles](EXPERIENCED.md) (1)" in out

    exp = render.render_experienced(jobs, today, companies)
    assert "Senior Firmware Engineer" in exp and "Software Engineer Intern" not in exp


def test_pipes_escaped():
    today = date(2026, 11, 28)
    out = render.table([mk("Intern | Neural", posted_at="2026-11-27")], today, {})
    assert "Intern \\| Neural" in out


def test_old_and_undated_active_postings_are_visible():
    today = date(2026, 11, 28)
    jobs = [
        mk("Edge Intern", sid="1", posted_at="2026-09-29"),    # exactly 60 days
        mk("Stale Intern", sid="2", posted_at="2026-09-28"),   # 61 days
        mk("Undated Intern", sid="3", baseline=True, first_seen="2026-11-28"),
        mk("Appeared Intern", sid="4", first_seen="2026-11-20"),
    ]
    out = render.render_readme(jobs, today, [{"name": "Acme"}], TEMPLATE)
    assert "Edge Intern" in out and "Appeared Intern" in out
    assert "Stale Intern" in out and "Undated Intern" in out
    assert "**4 open roles" in out and "older and undated" in out


def test_missing_date_keeps_the_known_one():
    ok = {"Acme|rippling"}
    s, _ = state.merge({}, [mk("A", source="rippling", posted_at="2026-11-01")], ok,
                       date(2026, 11, 2))
    s, _ = state.merge(s, [mk("A", source="rippling")], ok, date(2026, 11, 3))
    assert next(iter(s.values())).posted_at == "2026-11-01"


def test_readme_includes_research_sites(tmp_path):
    (tmp_path / "templates").mkdir()
    (tmp_path / "templates" / "README.template.md").write_text(TEMPLATE)
    today = date(2026, 11, 28)

    # no search yet: no section and no contents entry
    render.write_all(tmp_path, [], today, [])
    out = (tmp_path / "README.md").read_text()
    assert "{{" not in out and "Research Opportunities" not in out

    site = {"id": "1", "title": "Neural Science", "host": "Test U", "location": "Boston, MA",
            "start": "2025-01-01", "end": "2028-01-01", "website": "",
            "award_url": "https://x/1", "relevance": "strong", "bci": False}
    (tmp_path / "data").mkdir(exist_ok=True)
    (tmp_path / "data" / "nsf_reu_sites.json").write_text(
        json.dumps({"updated": "2026-11-28", "sites": [site]}))
    render.write_all(tmp_path, [], today, [])
    out = (tmp_path / "README.md").read_text()
    assert "[Research Opportunities](#research) (1)" in out
    assert "## Research Opportunities" in out and "[Neural Science](https://x/1)" in out
    assert "### Summer programs" not in out


def test_readme_includes_curated_summer_programs(tmp_path):
    (tmp_path / "templates").mkdir()
    (tmp_path / "templates" / "README.template.md").write_text(TEMPLATE)
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "summer_programs.yaml").write_text(
        "programs:\n"
        "  - title: Summer Research Training Program (SRTP)\n"
        "    host: University of California, San Francisco\n"
        "    location: San Francisco, CA\n"
        "    website: https://graduate.ucsf.edu/academics/srtp\n"
        "    deadline: 2027-02-01\n"
    )
    site = {"id": "1", "title": "Neural Science", "host": "Test U", "location": "Boston, MA",
            "start": "2025-01-01", "end": "2028-01-01", "website": "",
            "award_url": "https://x/1", "relevance": "strong", "bci": False}
    (tmp_path / "data" / "nsf_reu_sites.json").write_text(
        json.dumps({"updated": "2026-11-28", "sites": [site]}))
    render.write_all(tmp_path, [], date(2026, 11, 28), [])
    out = (tmp_path / "README.md").read_text()
    assert "[Research Opportunities](#research) (2)" in out
    assert "### Summer programs" in out
    assert "[Summer Research Training Program (SRTP)](https://graduate.ucsf.edu/academics/srtp)" in out
    assert "Feb 1, 2027" in out
    assert "### NSF REU Sites" in out and "[Neural Science](https://x/1)" in out


def test_site_feed_includes_older_active_jobs_and_curated(tmp_path):
    (tmp_path / "templates").mkdir()
    (tmp_path / "templates/README.template.md").write_text(TEMPLATE)
    (tmp_path / "data").mkdir()
    (tmp_path / "data/summer_programs.yaml").write_text(
        "programs:\n"
        "  - title: Summer Research\n"
        "    host: Test University\n"
        "    website: https://example.edu/summer\n"
        "    cycle: 2027\n"
        "    deadline: 2027-02-01\n"
    )
    old = mk("Old Intern", posted_at="2025-01-01")
    undated = mk("Undated Intern", sid="2", baseline=True)
    closed = mk("Closed Intern", sid="3", posted_at="2026-12-25")
    closed.closed_at = "2026-12-26"
    render.write_all(tmp_path, [old, undated, closed], date(2026, 12, 26), [])
    data = json.loads((tmp_path / "data/opportunities.json").read_text())
    assert {x["title"] for x in data["listings"]} == {
        "Old Intern", "Undated Intern", "Summer Research"}
    assert next(x for x in data["listings"] if x["kind"] == "program")["deadline"] == "2027-02-01"


def test_failed_source_ages_out_of_public_views_without_closing_job(tmp_path):
    from ntj import health

    (tmp_path / "templates").mkdir()
    (tmp_path / "templates/README.template.md").write_text(TEMPLATE)
    job = mk("Firmware Intern", last_seen="2026-12-17")
    key = state.source_key(job)
    path = tmp_path / "data/source_health.json"
    for day, status, published in [(24, "error", True), (25, "error", False),
                                   (26, "partial_pending", False), (27, "ok", True)]:
        today = date(2026, 12, day)
        if status == "ok":
            job.last_seen = today.isoformat()
        health.save(path, {key: {"status": status}}, today)
        render.write_all(tmp_path, [job], today, [])
        assert (job.title in (tmp_path / "README.md").read_text()) == published
        feed = json.loads((tmp_path / "data/opportunities.json").read_text())
        assert bool(feed["listings"]) == published
        assert job.active


def test_display_location_keeps_all_locations_and_full_search_text(tmp_path):
    from ntj.site import payload

    locations = "Fremont, California, United States; Austin, Texas, United States"
    job = mk("Firmware Intern", location=locations)
    row = payload(tmp_path, [job], date(2026, 12, 27), [])["listings"][0]
    assert row["location"] == locations
    assert row["location_short"] == "Fremont, CA · Austin, TX"
    assert render.short_location("Boston, MA [On-Site / Hybrid]") == "Boston, MA (Hybrid)"
    assert render.short_location("Columbus") == "Columbus"
