from datetime import date

import pytest
import yaml

from ntj import issues

JOB_BODY = """### Company

BrainGate Consortium

### Role title

Research Assistant, Neural Decoding

### Link to posting

https://example.edu/jobs/123

### Location

Providence, RI

### Level

Entry

### Track

ML & Data

### Application deadline (optional)

_No response_

### Anything else?

_No response_
"""

COMPANY_BODY = """### Company name

Acme Neuro

### Careers page

https://jobs.lever.co/acmeneuro

### What they work on

EEG wearables
"""


def test_parse_form():
    f = issues.parse_issue_form(JOB_BODY)
    assert f["company"] == "BrainGate Consortium"
    assert f["link_to_posting"] == "https://example.edu/jobs/123"
    assert f["application_deadline_optional"] == ""


def test_to_manual_job_defaults_expiry():
    j = issues.to_manual_job(issues.parse_issue_form(JOB_BODY), date(2026, 11, 28), "someone")
    assert j["level"] == "Entry" and j["track"] == "ML & Data"
    assert j["expires"] == "2027-02-26"
    assert j["added_by"] == "someone"


def test_rejects_bad_url_and_deadline():
    f = issues.parse_issue_form(JOB_BODY.replace("https://example.edu/jobs/123", "not a link"))
    with pytest.raises(issues.SubmissionError):
        issues.to_manual_job(f, date(2026, 11, 28))
    f = issues.parse_issue_form(JOB_BODY.replace(
        "### Application deadline (optional)\n\n_No response_",
        "### Application deadline (optional)\n\nnext friday"))
    with pytest.raises(issues.SubmissionError):
        issues.to_manual_job(f, date(2026, 11, 28))


def test_add_manual_job_dedupes(tmp_path):
    p = tmp_path / "manual.yaml"
    j = issues.to_manual_job(issues.parse_issue_form(JOB_BODY), date(2026, 11, 28))
    issues.add_manual_job(p, j)
    with pytest.raises(issues.SubmissionError):
        issues.add_manual_job(p, j)
    with pytest.raises(issues.SubmissionError):
        issues.add_manual_job(tmp_path / "other.yaml", j, tracked_urls={j["url"]})
    assert len(issues.load_manual(p)) == 1


@pytest.mark.parametrize("url,expected", [
    ("https://job-boards.greenhouse.io/neuralink/jobs/1", ("greenhouse", "neuralink")),
    ("https://boards.greenhouse.io/synchron", ("greenhouse", "synchron")),
    ("https://jobs.lever.co/neurable/abc", ("lever", "neurable")),
    ("https://jobs.ashbyhq.com/forest", ("ashby", "forest")),
    ("https://apply.workable.com/precision-neuroscience/", ("workable", "precision-neuroscience")),
    ("https://ats.rippling.com/blackrockneurotech/jobs", ("rippling", "blackrockneurotech")),
    ("https://paradromics.com/careers", None),
])
def test_detect_ats(url, expected):
    assert issues.detect_ats_from_url(url) == expected


def test_add_company_keeps_comments(tmp_path):
    p = tmp_path / "companies.yaml"
    p.write_text("# header comment\ncompanies:\n  - name: Existing\n    ats: manual\n")
    entry = issues.to_company(issues.parse_issue_form(COMPANY_BODY))
    assert entry["ats"] == "lever" and entry["slug"] == "acmeneuro"
    issues.add_company(p, entry)
    text = p.read_text()
    assert text.startswith("# header comment")
    names = [c["name"] for c in yaml.safe_load(text)["companies"]]
    assert names == ["Existing", "Acme Neuro"]
    with pytest.raises(issues.SubmissionError):
        issues.add_company(p, entry)
