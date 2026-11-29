import json
from pathlib import Path

import pytest

from ntj.cli import fixture_getter
from ntj.fetchers import fetch_company, strip_html, to_iso_date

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
