import json
import shutil
from pathlib import Path

import pytest
import yaml


ROOT = Path(__file__).parents[1]

JOB_BODY = """### Company

Brown University

### Role title

Undergraduate Research Assistant, BCI Lab

### Link to posting

https://example.edu/jobs/42

### Location

Providence, RI

### Level

Intern

### Track

Neuroscience & Research

### Application deadline (optional)

2027-01-15
"""


@pytest.fixture
def repo(tmp_path, monkeypatch):
    for name in ("companies.yaml", "templates", "data"):
        src = ROOT / name
        (shutil.copytree if src.is_dir() else shutil.copy)(src, tmp_path / name)
    (tmp_path / "data" / "jobs.json").unlink(missing_ok=True)
    monkeypatch.setenv("NTJ_ROOT", str(tmp_path))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "ignored-legacy-key")
    import importlib

    import ntj.cli
    importlib.reload(ntj.cli)
    return tmp_path, ntj.cli


def test_issue_to_readme(repo, monkeypatch):
    root, cli = repo
    out = root / "gh_output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    body = root / "body.md"
    body.write_text(JOB_BODY)

    assert cli.main(["issue", "job", str(body), "--submitter", "tester"]) == 0
    assert "pr_title<<__EOF__\nAdd job: Brown University" in out.read_text()
    manual = yaml.safe_load((root / "data" / "manual_jobs.yaml").read_text())["jobs"]
    assert manual[0]["expires"] == "2027-01-15"

    # submitting the same link again is rejected with a reason
    assert cli.main(["issue", "job", str(body)]) == 2
    assert "already been submitted" in out.read_text()

    # the job shows up in the README after an update
    fixtures = ROOT / "tests" / "fixtures"
    assert cli.main(["update", "--fixtures", str(fixtures),
                     "--today", "2026-11-28"]) == 0
    readme = (root / "README.md").read_text()
    intern = readme.split("## Internships")[1].split("## New Grad")[0]
    assert "Undergraduate Research Assistant, BCI Lab" in intern

    # once the deadline passes it closes
    cli.main(["update", "--fixtures", str(fixtures), "--today", "2027-01-20"])
    data = json.loads((root / "data" / "jobs.json").read_text())
    ra = next(j for j in data["jobs"] if j["company"] == "Brown University")
    assert ra["closed_at"] == "2027-01-20"


def test_company_issue(repo):
    root, cli = repo
    body = root / "c.md"
    body.write_text("### Company name\n\nAcme Neuro\n\n### Careers page\n\n"
                    "https://jobs.ashbyhq.com/acme\n\n### What they work on\n\nEEG\n")
    assert cli.main(["issue", "company", str(body)]) == 0
    companies = yaml.safe_load((root / "companies.yaml").read_text())["companies"]
    acme = companies[-1]
    assert acme == {"name": "Acme Neuro", "ats": "ashby", "slug": "acme",
                    "website": "https://jobs.ashbyhq.com/acme", "focus": "EEG",
                    "verified": False}

