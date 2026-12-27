import json
from datetime import date
from urllib.parse import parse_qs, urlparse

import pytest

from ntj import reu

TODAY = date(2026, 11, 28)


def award(aid, title, abstract="", host="Test University", city="Boston", **kw):
    return {"id": str(aid), "title": title, "abstractText": abstract,
            "awardeeName": host, "awardeeCity": city, "awardeeStateCode": "MA",
            "startDate": "03/01/2025", "expDate": "02/29/2028",
            "piFirstName": "Ada", "piLastName": "Lovelace", **kw}


STRONG = award(1, "REU Site: Neural Engineering and Brain-Computer Interfaces",
               "Apply at https://etap.nsf.gov/award/1 or visit www.example.edu/reu.")
RELATED = award(2, "Collaborative Research: REU Site: Signals and Sensing",
                "Students record EEG, study the brain, and analyze neural data.")
ML_ONLY = award(3, "REU Site: Deep Learning",
                "Train neural networks. Neural network design, neural-network pruning.")
NOT_REU = award(4, "CAREER: Circuits of the Brain", "brain brain brain neuroscience")
PASSING = award(5, "REU Site: Robotics", "Robots are inspired by the brain.")


def pages(*batches, total=None):
    """A fake getter serving one canned response per request, and logging URLs."""
    calls = []
    if total is None:
        total = sum(len(b) for b in batches if isinstance(b, list))

    def get(url):
        calls.append(url)
        batch = batches[len(calls) - 1]
        if isinstance(batch, Exception):
            raise batch
        if isinstance(batch, dict):
            return batch
        return {"response": {"award": batch, "metadata": {"totalCount": total}}}

    get.calls = calls
    return get


def filler(n, start=100):
    return [award(start + i, "REU Site: Geology") for i in range(n)]


def no_sleep(_):
    pass


def test_filtering_and_scoring():
    sites = reu.filter_sites([ML_ONLY, NOT_REU, PASSING, RELATED, STRONG])
    assert [(s["id"], s["relevance"], s["bci"]) for s in sites] == [
        ("1", "strong", True), ("2", "related", False)]


def test_cleaned_record():
    s = reu.to_site(STRONG)
    assert s == {
        "id": "1", "title": "Neural Engineering and Brain-Computer Interfaces",
        "host": "Test University", "location": "Boston, MA",
        "start": "2025-03-01", "end": "2028-02-29", "pi": "Ada Lovelace",
        "website": "https://www.example.edu/reu",
        "award_url": "https://www.nsf.gov/awardsearch/showAward?AWD_ID=1",
        "relevance": "strong", "bci": True,
    }
    assert reu.to_site(RELATED)["title"] == "Signals and Sensing"
    assert reu.find_website("See https://www.nsf.gov/x and http://nsf.gov.") == ""
    assert reu.find_website("(http://lab.edu/reu).") == "http://lab.edu/reu"


@pytest.mark.parametrize("raw, want", [
    ("OHIO STATE UNIVERSITY, THE", "The Ohio State University"),
    ("UNIVERSITY OF IOWA", "University of Iowa"),
    ("CUNY Brooklyn College", "CUNY Brooklyn College"),
    ("THE UNIVERSITY OF AKRON", "The University of Akron"),
    ("TEXAS A&M UNIVERSITY", "Texas A&M University"),
    ("UNIVERSITY OF WISCONSIN-MADISON", "University of Wisconsin-Madison"),
])
def test_name_casing(raw, want):
    assert reu.fix_case(raw) == want


def test_request_params_and_paging():
    get, naps = pages(filler(25), filler(25, 200), [STRONG]), []
    awards, n = reu.fetch_awards(get, TODAY, naps.append)
    assert (len(awards), n) == (51, 3)
    queries = [parse_qs(urlparse(u).query) for u in get.calls]
    assert [q["offset"] for q in queries] == [["0"], ["25"], ["50"]]
    assert queries[0]["keyword"] == ['"REU Site"']
    assert "keyword=%22REU+Site%22" in get.calls[0]
    assert queries[0]["expDateStart"] == ["11/28/2026"]
    assert queries[0]["rpp"] == ["3000"]
    assert "abstractText" in queries[0]["printFields"][0].split(",")
    assert naps == [reu.DELAY, reu.DELAY]


def write_cache(path, updated, sites=()):
    path.write_text(json.dumps({"updated": updated, "sites": list(sites)}))


def test_fresh_cache_skips_the_search(tmp_path):
    path = tmp_path / "c.json"
    write_cache(path, "2026-11-21")                     # exactly 7 days old
    get = pages()
    data, stats = reu.refresh(path, get, TODAY, sleep=no_sleep)
    assert stats is None and not get.calls and data["updated"] == "2026-11-21"


@pytest.mark.parametrize("updated, force", [("2026-11-20", False), ("2026-11-27", True)])
def test_stale_or_forced_cache_searches(tmp_path, updated, force):
    path = tmp_path / "c.json"
    write_cache(path, updated)
    data, stats = reu.refresh(path, pages([STRONG]), TODAY, force=force, sleep=no_sleep)
    assert stats == {"awards": 1, "pages": 1}
    assert json.loads(path.read_text()) == data and data["updated"] == "2026-11-28"


@pytest.mark.parametrize("batches", [
    [OSError("down")],
    [filler(25), OSError("down")],                       # a later page fails
    [filler(25), {"response": {"serviceNotification": [{"message": "bad"}]}}],
    [filler(25), {}],
    [filler(25), filler(25), filler(10)],                # repeats, so awards missing
    [filler(25), []],                                    # stops short of the total
    [{"response": {"award": [STRONG]}}],                 # no totalCount to check
    [[]],
])
def test_failed_search_keeps_the_old_cache(tmp_path, batches):
    path = tmp_path / "c.json"
    write_cache(path, "2026-01-01", [{"id": "old"}])
    before = path.read_text()
    with pytest.raises((OSError, RuntimeError)):
        reu.refresh(path, pages(*batches, total=60), TODAY, sleep=no_sleep)
    assert path.read_text() == before
    assert list(tmp_path.iterdir()) == [path]


def test_page_cap_raises(monkeypatch):
    monkeypatch.setattr(reu, "MAX_PAGES", 2)
    with pytest.raises(RuntimeError, match="partial"):
        reu.fetch_awards(pages(filler(25), filler(25, 200), total=99), TODAY, no_sleep)


def test_render_skips_curated_and_shows_years(tmp_path):
    sites = reu.filter_sites([STRONG, RELATED,
                              award(6, "REU Site: Brain | Behavior", "")])
    (tmp_path / "data").mkdir()
    (tmp_path / reu.CURATED_PATH).write_text("programs:\n  - name: X\n    nsf_award: 2\n")
    out = reu.write_page(tmp_path, {"updated": "2026-11-28", "sites": sites})
    text = out.read_text()
    assert out.name == "NSF_REU.md"
    assert "## Auto-discovered NSF REU Sites" in text and "Last searched 2026-11-28" in text
    assert "citizenship or permanent residency" in text and "deadlines" in text
    assert "2025–2028" in text
    assert "🧠 [Neural Engineering" in text and "(https://www.example.edu/reu)" in text
    assert "Brain \\| Behavior" in text
    assert "Signals and Sensing" not in text and "_None found._" in text


def test_appends_to_shared_page_once(tmp_path):
    shared = tmp_path / "SUMMER_RESEARCH.md"
    shared.write_text("# Summer research\n\nHand written.\n")
    data = {"updated": "2026-11-28", "sites": reu.filter_sites([STRONG])}
    reu.write_page(tmp_path, data)
    reu.write_page(tmp_path, data)
    text = shared.read_text()
    assert text.startswith("# Summer research\n\nHand written.")
    assert text.count("## Auto-discovered NSF REU Sites") == 1
    assert not (tmp_path / "NSF_REU.md").exists()


# Real cases from the first live runs (abstract wording shortened).
@pytest.mark.parametrize("abstract", [
    # 2447759, a general biology site naming a department and listing projects
    "Mentors are in the Departments of Integrative Biology, Molecular Cell Biology, "
    "Neurosciences, or Plant and Microbial Biology, working on projects such as the "
    "neurobiology of social behaviors in voles, brain plasticity and plant pathogenesis.",
    # computing, not neuroscience (2547887, 2614708)
    "Neuromorphic computing, neuromorphic hardware and brain-inspired computing.",
    # accessibility (2348926, 2349121)
    "Neurodiversity, neurodiverse children and neurodivergent students.",
])
def test_live_false_positives(abstract):
    assert reu.to_site(award(9, "REU Site: Something Else", abstract)) is None


def test_live_false_negatives():
    # 2447707 was only "related" because "neural science" did not count
    s = reu.to_site(award(9, "REU Site: in Neural Science"))
    assert (s["title"], s["relevance"]) == ("Neural Science", "strong")
    # 2447577 spells EEG out
    assert reu.NEURO_RX.search("brain imaging such as electroencephalography")
    assert len(reu.NEURO_RX.findall("electroencephalography")) == 1


@pytest.mark.parametrize("raw, want", [
    ("REU Site in Physics at Howard University", "Physics at Howard University"),
    ("REU-Site:  Summer Fellowships", "Summer Fellowships"),
    ("Research Infrastructure: REU Site: Robustness", "Robustness"),
    ("Collaborative Research: REU Site, NanoNYC", "NanoNYC"),
    ("NSF REU SITE:  ASSET", "ASSET"),
])
def test_live_title_prefixes(raw, want):
    assert reu._PREFIX_RX.sub("", " ".join(raw.split())) == want


def test_nsf_portal_is_not_a_site_website():
    # 2548105 links NSF's application portal on its other domain
    assert reu.find_website("Apply via https://www.nsfetap.org/).") == ""


def test_overrides_fix_names_add_links_and_exclude(tmp_path):
    sites = reu.filter_sites([STRONG, RELATED])
    (tmp_path / "data").mkdir()
    (tmp_path / reu.OVERRIDES_PATH).write_text(
        "exclude:\n  \"2\": loose fit\n"
        "hosts:\n  Test University: Test U\n"
        "locations:\n  Boston, MA: Cambridge, MA\n"
        "sites:\n  \"1\":\n    title: Short\n    website: https://lab.edu/reu\n")
    fixed = reu.apply_overrides(sites, tmp_path / reu.OVERRIDES_PATH)
    assert [(s["id"], s["title"], s["host"], s["location"], s["website"]) for s in fixed] == [
        ("1", "Short", "Test U", "Cambridge, MA", "https://lab.edu/reu")]
    assert sites[0]["host"] == "Test University"        # the cached data is not changed
    text = reu.write_page(tmp_path, {"updated": "2026-11-28", "sites": sites}).read_text()
    assert "[Short](https://lab.edu/reu)" in text and "Signals and Sensing" not in text


def test_no_overrides_file_changes_nothing(tmp_path):
    sites = reu.filter_sites([STRONG])
    assert reu.apply_overrides(sites, tmp_path / "missing.yaml") == sites


def test_load_and_render_curated_programs(tmp_path):
    path = tmp_path / "summer_programs.yaml"
    path.write_text(
        "programs:\n"
        "  - title: Summer Research Training Program (SRTP)\n"
        "    host: University of California, San Francisco\n"
        "    location: San Francisco, CA\n"
        "    website: https://graduate.ucsf.edu/academics/srtp\n"
        "    deadline: 2027-02-01\n"
        "  - name: Missing website is skipped\n"
    )
    curated = reu.load_curated(path)
    assert curated == [{
        "title": "Summer Research Training Program (SRTP)",
        "host": "University of California, San Francisco",
        "location": "San Francisco, CA",
        "website": "https://graduate.ucsf.edu/academics/srtp",
        "deadline": "2027-02-01",
        "opens": "", "cycle": "", "focus": "", "verified_on": "",
    }]
    text = reu.render_research(
        {"updated": "2026-11-28", "sites": reu.filter_sites([STRONG])},
        reu.filter_sites([STRONG]),
        curated,
    )
    assert "## Research Opportunities" in text
    assert "### Summer programs" in text
    assert "[Summer Research Training Program (SRTP)](https://graduate.ucsf.edu/academics/srtp)" in text
    assert "Feb 1, 2027" in text
    assert "### NSF REU Sites" in text and "🧠 [Neural Engineering" in text
    assert reu.load_curated(tmp_path / "missing.yaml") == []
