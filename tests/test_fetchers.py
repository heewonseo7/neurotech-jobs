import json
from pathlib import Path

import pytest

from ntj.cli import fixture_getter
from ntj.fetchers import fetch_company, strip_html, to_iso_date
from ntj.http import FetchError

FIX = Path(__file__).parent / "fixtures"
get = fixture_getter(FIX)


def test_greenhouse():
    jobs = fetch_company({"name": "Neuralink", "ats": "greenhouse", "slug": "neuralink"}, get)
    assert len(jobs) == 5
    j = jobs[0]
    assert j.title == "Software Engineer Intern, BCI Applications"
    assert j.location.startswith("Fremont")
    assert j.department == "BCI Applications"
    assert j.posted_at == "2026-11-25"
    assert "Summer 2027" in j.description and "<p>" not in j.description


def test_lever():
    jobs = fetch_company({"name": "Neurable", "ats": "lever", "slug": "neurable"}, get)
    assert [j.title for j in jobs] == ["Neuroscience Research Intern", "Senior Firmware Engineer"]
    assert jobs[1].remote is True
    assert jobs[0].posted_at is not None


def test_ashby_skips_unlisted_and_joins_locations():
    jobs = fetch_company({"name": "Forest", "ats": "ashby", "slug": "forestneurotech"}, get)
    assert len(jobs) == 1
    assert jobs[0].location == "San Francisco, CA / Remote"


def test_workable():
    jobs = fetch_company({"name": "Precision", "ats": "workable", "slug": "precision-neuroscience"}, get)
    assert jobs[0].location == "New York, New York, United States"
    assert jobs[0].source_id == "AB12CD"


def test_rippling_merges_locations():
    jobs = fetch_company({"name": "Blackrock", "ats": "rippling", "slug": "blackrockneurotech"}, get)
    assert len(jobs) == 2
    lead = next(j for j in jobs if "Lead" in j.title)
    assert lead.location == "Salt Lake City, UT / Plymouth, MN"


def test_manual_company_fetches_nothing():
    assert fetch_company({"name": "X", "ats": "manual"}, get) == []


def test_unknown_ats():
    with pytest.raises(ValueError):
        fetch_company({"name": "X", "ats": "workday", "slug": "x"}, get)


def test_helpers():
    assert strip_html("&lt;b&gt;hi&lt;/b&gt;  there") == "hi there"
    assert to_iso_date("2026-11-25T10:00:00Z") == "2026-11-25"
    assert to_iso_date(1764000000000) == "2025-11-24"
    assert to_iso_date("garbage") is None


def test_ids_are_stable():
    a = fetch_company({"name": "Neuralink", "ats": "greenhouse", "slug": "neuralink"}, get)
    b = fetch_company({"name": "Neuralink", "ats": "greenhouse", "slug": "neuralink"}, get)
    assert [j.id for j in a] == [j.id for j in b]
    assert len({j.id for j in a}) == len(a)


def fake(pages):
    """A getter serving canned responses by exact URL."""
    def get(url, text=False):
        return pages[url]
    return get


def one(ats, pages, **extra):
    jobs = fetch_company({"name": "Co", "ats": ats, "slug": "co", **extra}, fake(pages))
    assert len(jobs) == 1
    return jobs[0]


def test_rippling_reads_date_from_job_record():
    board = "https://api.rippling.com/platform/api/ats/v1/board/co/jobs"
    j = one("rippling", {
        board: [{"uuid": "u1", "name": "Engineer", "url": "https://x/u1"}],
        f"{board}/u1": {"createdOn": "2026-11-01T10:00:00-07:00",
                        "description": {"company": "About us", "role": "<p>Build</p>"}},
    })
    assert (j.posted_at, j.description) == ("2026-11-01", "Build")


def test_personio():
    xml = ("<workzag-jobs><position><id>7</id><office>Berlin</office><name>Engineer</name>"
           "<createdAt>2026-11-01T10:00:00+00:00</createdAt></position></workzag-jobs>")
    j = one("personio", {"https://co.jobs.personio.com/xml?language=en": xml})
    assert j.url == "https://co.jobs.personio.com/job/7" and j.posted_at == "2026-11-01"


def test_bamboohr():
    j = one("bamboohr", {
        "https://co.bamboohr.com/careers/list": {"result": [
            {"id": "5", "jobOpeningName": "Engineer",
             "atsLocation": {"city": "Toronto", "country": "Canada"}}]},
        "https://co.bamboohr.com/careers/5/detail": {
            "result": {"jobOpening": {"datePosted": "2026-11-01"}}},
    })
    assert (j.location, j.posted_at) == ("Toronto, Canada", "2026-11-01")


def test_jazzhr():
    url = "https://co.applytojob.com/apply/abc123/Engineer"
    board = f"""<h3 class='list-group-item-heading'>
        <a href="{url}"> Engineer </a></h3>
        <ul class='list-inline'><li><i class='fa fa-map-marker'></i>Austin, TX</li></ul>"""
    page = ('<script type="application/ld+json">{"@type": "JobPosting", '
            '"datePosted": "2026-11-01"}</script>')
    j = one("jazzhr", {"https://co.applytojob.com/apply": board, url: page})
    assert (j.title, j.location, j.posted_at, j.source_id) == (
        "Engineer", "Austin, TX", "2026-11-01", "abc123")


def test_polymer():
    board = "https://api.polymer.co/v1/hire/organizations/co/jobs"
    j = one("polymer", {
        board: {"items": [{"id": 3, "title": "R&amp;D Engineer",
                           "job_post_url": "https://x/3",
                           "published_at": "2026-11-01T10:00:00.000Z"}],
                "meta": {"next_page": None}},
        f"{board}/3": {"description": "<p>Build</p>"},
    })
    assert (j.title, j.posted_at) == ("R&D Engineer", "2026-11-01")


def test_recruitee():
    j = one("recruitee", {"https://co.recruitee.com/api/offers/": {"offers": [
        {"id": 1, "title": "Engineer", "careers_url": "https://x/1",
         "published_at": "2026-11-01 10:00:00 UTC"}]}})
    assert j.posted_at == "2026-11-01"


def test_adp():
    from ntj.fetchers import ADP_API
    j = one("adp", {ADP_API.format(cid="co", cc="1_2"): {"jobRequisitions": [
        {"itemID": "9_1", "requisitionTitle": "Engineer", "postDate": "2026-11-01T23:00:00",
         "requisitionLocations": [{"nameCode": {"shortName": " San Diego, CA, US"}}]}]}},
        cc_id="1_2")
    assert (j.location, j.posted_at) == ("San Diego, CA, US", "2026-11-01")
    assert j.url.endswith("jobId=9_1")


def test_kula():
    j = one("kula", {"https://co.test/api/job-listings": {"data": [
        {"id": 1, "title": "Engineer", "job_board_url": "https://x/1",
         "posted_at": "2026-11-01T10:00:00Z",
         "offices": [{"city": "Chicago", "state": "Illinois", "country": "United States"}]}]}},
        feed="https://co.test/api/job-listings")
    assert (j.location, j.posted_at) == ("Chicago, Illinois, United States", "2026-11-01")


def test_science_has_no_dates_and_rejects_empty_page():
    url = "https://science.xyz/careers/open-positions/"
    page = ('<article id="bci"><h3 class="t">BCI</h3><ul><li>'
            '<a class="arrow" href="/careers/engineer-1"><div><h4 class="t"> Engineer </h4>'
            '<div class="job-list__description"> Alameda, CA </div></div></a></li></ul></article>')
    j = one("science", {url: page})
    assert (j.department, j.url, j.posted_at) == (
        "BCI", "https://science.xyz/careers/engineer-1", None)
    with pytest.raises(ValueError):
        fetch_company({"name": "Co", "ats": "science"}, fake({url: "<html></html>"}))


def test_only_filters_shared_boards():
    board = "https://api.lever.co/v0/postings/co?mode=json"
    rows = [{"id": i, "text": t, "hostedUrl": f"https://x/{i}"}
            for i, t in enumerate(["E11 Bio - Scientist", "Ocean Scientist"])]
    assert one("lever", {board: rows}, only="E11 Bio").title == "E11 Bio - Scientist"


def test_jazzhr_on_saved_paradromics_pages():
    def saved(url, text=False):
        if url == "https://paradromicsinc.applytojob.com/apply":
            return (FIX / "jazzhr_paradromicsinc.html").read_text()
        return (FIX / f"jazzhr_paradromicsinc_{url.split('/')[-2]}.html").read_text()

    jobs = fetch_company({"name": "Paradromics", "ats": "jazzhr",
                          "slug": "paradromicsinc"}, saved)
    assert [(j.title, j.location, j.posted_at) for j in jobs] == [
        ("Controller", "Austin, TX", "2026-11-12"),
        # some live job pages carry no JobPosting block, so no date
        ("Embedded Software Engineer", "Austin, TX", None),
    ]
    assert "Controller" in jobs[0].description


@pytest.mark.parametrize("ats,data", [("greenhouse", {"error": "unavailable"}),
                                      ("lever", {"message": "rate limited"}),
                                      ("ashby", {"jobs": None}),
                                      ("rippling", {"error": "unavailable"})])
def test_malformed_board_is_not_an_empty_board(ats, data):
    from ntj.fetchers import ENDPOINTS
    board = ENDPOINTS[ats].format(slug="co")
    with pytest.raises(FetchError):
        fetch_company({"ats": ats, "name": "Co", "slug": "co"}, fake({board: data}))


def test_neurable_direct_careers_page():
    url = "https://www.neurable.com/careers"
    row = """<div class="career3_title-heading">
        <div class="title">Firmware Engineer</div><div>Boston, MA [On-Site / Hybrid]</div>
        </div><a href="/career/firmware-engineer" class="button">Apply Now</a>"""
    network = row.replace("firmware-engineer", "join-neurables-talent-network")
    company = {"name": "Neurable", "ats": "neurable"}
    jobs = fetch_company(company, fake({url: row + network}))
    assert len(jobs) == 1
    assert jobs[0].url == "https://www.neurable.com/career/firmware-engineer"
    assert jobs[0].title == "Firmware Engineer"
    assert jobs[0].location == "Boston, MA [On-Site / Hybrid]"
    for broken in ("", row + network.replace('href="', 'href="https://other.example')):
        with pytest.raises(FetchError, match="incomplete Neurable"):
            fetch_company(company, fake({url: broken}))


def test_ashby_hybrid_workplace_overrides_generic_remote_flag():
    url = "https://api.ashbyhq.com/posting-api/job-board/co?includeCompensation=true"
    posting = {"title": "Engineer", "jobUrl": "https://example.org/engineer",
               "workplaceType": "Hybrid", "isRemote": True}
    assert not one("ashby", {url: {"jobs": [posting]}}).remote
