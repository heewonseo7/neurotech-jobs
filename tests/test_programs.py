from datetime import date
from pathlib import Path

from ntj import programs, reu

TODAY = date(2026, 12, 26)
AMGEN = """
<main>
  <p>US summer research host institutions</p>
  <section><a href="https://example.edu/caltech">California Institute of Technology</a>
  <p>PROGRAM DATES: June 14 - August 20, 2027</p>
  <p>APPLICATION DEADLINE: February 1, 2027</p></section>
  <section><a href="https://example.edu/stanford">Stanford University</a>
  <p>PROGRAM DATES: June 19 – August 14, 2027</p>
  <p>APPLICATION DEADLINE: February 1, 2027</p></section>
  <section><a href="https://example.edu/howard">Howard University</a>
  <p>PROGRAM DATES: May 15 - July 18, 2026</p>
  <p>APPLICATION DEADLINE: February 1, 2027</p></section>
</main>
"""
LEADERSHIP = """
<main><p>Research placements for undergraduate summer students.</p>
<a href="/new-neuro">Neuroscience and Society Scholars</a>
<a href="/unrelated">Accounting fellowships</a>
<a href="mailto:research@example.edu">Neuroscience internship email</a>
</main>
"""


def test_deadlines_require_explicit_year_and_label():
    assert programs.deadline_candidates(
        "Applications close on Monday, February 1, 2027. "
        "Program starts June 2, 2027. Deadline: 14 January 2027."
    ) == ["2027-01-14", "2027-02-01"]
    assert programs.deadline_candidates("Applications due Feb. 1. Opens November 1, 2026.") == []
    assert programs.deadline_candidates("Deadline February 30, 2027") == []
    assert programs.deadline_candidates("References due January 1, 2027") == []


def test_amgen_extracts_rows_and_rejects_mixed_cycles():
    found, review = programs.discover_amgen(programs.Page(AMGEN, programs.AMGEN), TODAY)
    assert len(found) == 2
    assert found[0]["host"] == "California Institute of Technology"
    assert found[0]["deadline"] == "2027-02-01"
    assert found[0]["cycle"] == "2027"
    assert len(review) == 1 and review[0]["host"] == "Howard University"


def test_relevant_named_links_only():
    links = programs.discover_links(programs.Page(LEADERSHIP, programs.LEADERSHIP))
    assert len(links) == 1
    assert links[0]["website"].endswith("/new-neuro")


def test_monitor_retains_known_data_on_failure_and_dedupes(tmp_path):
    (tmp_path / "data").mkdir()
    (tmp_path / reu.CURATED_PATH).write_text(
        "programs:\n  - title: SSRP\n    host: Stanford University\n"
        "    website: https://example.edu/ssrp\n    deadline: 2027-02-01\n"
        "    cycle: 2027\ndirectories:\n"
        f"  - title: Amgen\n    website: {programs.AMGEN}\n"
        f"  - title: Leadership Alliance\n    website: {programs.LEADERSHIP}\n"
    )
    pages = {programs.AMGEN: AMGEN, programs.LEADERSHIP: LEADERSHIP,
             "https://example.edu/ssrp": "<main>Application deadline: February 2, 2027.</main>"}
    calls = []
    def fetch(url, text=True):
        calls.append(url)
        return pages[url]
    initial = programs.refresh(tmp_path, fetch, TODAY)
    assert initial["programs"]["https://example.edu/ssrp"]["review"]
    catalog = programs.catalog(tmp_path)
    assert len(catalog) == 2  # Stanford Amgen is the curated SSRP
    assert catalog[0]["deadline"] == "2027-02-01"  # no silent edit from scraper
    assert catalog[0]["review_note"]
    assert len(programs.review_queue(tmp_path)) == 3
    calls.clear()
    programs.refresh(tmp_path, fetch, TODAY)
    assert not calls
    pages.pop(programs.AMGEN)
    updated = programs.refresh(tmp_path, fetch, date(2027, 1, 3), force=True)
    assert updated["directories"][programs.AMGEN]["status"] == "error"
    assert len(programs.catalog(tmp_path)) == 2
    assert updated["directories"][programs.AMGEN]["last_success"] == TODAY.isoformat()


def test_canonical_url_normalizes_tracking_without_losing_query():
    assert programs.canonical_url("https://EXAMPLE.edu/prog/?b=2&utm_source=x&a=1#apply") == (
        "https://example.edu/prog?a=1&b=2")
    assert programs.canonical_url("javascript:alert(1)") == ""


def test_program_status_directory_deadline_is_not_open_confirmation():
    record = {"deadline": "2027-02-01", "cycle": "2027", "source": "directory"}
    assert reu.program_status(record, TODAY) == "Directory deadline; check host"
    assert reu.program_status(record, date(2027, 2, 2)) == "Deadline passed"


def test_public_catalog_uses_the_current_cycle_and_includes_deadline_day(monkeypatch, tmp_path):
    future = {"cycle": "2027", "deadline": "2027-02-01", "review_note": "Check site"}
    old = {"cycle": "2026", "deadline": None}
    monkeypatch.setattr(programs, "catalog", lambda root: [old, future])
    assert programs.current_programs(tmp_path, date(2027, 2, 1)) == [future]
    assert not programs.current_programs(tmp_path, date(2027, 2, 2))
