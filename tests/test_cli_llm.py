import json
import shutil
from pathlib import Path

import pytest
import yaml

from ntj import llm
from ntj.models import Job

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
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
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
    assert cli.main(["update", "--fixtures", str(fixtures), "--no-llm",
                     "--today", "2026-11-28"]) == 0
    readme = (root / "README.md").read_text()
    intern = readme.split("## Internships")[1].split("## New Grad")[0]
    assert "Undergraduate Research Assistant, BCI Lab" in intern

    # once the deadline passes it closes
    cli.main(["update", "--fixtures", str(fixtures), "--no-llm", "--today", "2027-01-20"])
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


def test_llm_refine_uses_cache_and_validates(monkeypatch):
    jobs = [Job(company="X", title="Wizard", url="u1", track="Other", level="Mid"),
            Job(company="X", title="Gizmo Person", url="u2", track="Other", level="Mid"),
            Job(company="X", title="Firmware Engineer", url="u3", track="Hardware & Embedded")]
    calls = []

    def fake_call(prompt, key, model):
        calls.append(prompt)
        return json.dumps([
            {"id": jobs[0].id, "track": "ML & Data", "level": "Senior"},
            {"id": jobs[1].id, "track": "Made Up Track", "level": "Mid"},  # rejected
        ])

    monkeypatch.setattr(llm, "_call", fake_call)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    cache: dict = {}
    assert llm.refine(jobs, cache) == 1
    assert jobs[0].track == "ML & Data" and jobs[0].level == "Senior"
    assert jobs[1].track == "Other"
    assert "Firmware" not in calls[0]  # only 'Other' jobs are sent

    # second run: cached job is applied without a call, invalid one retried
    again = [Job(company="X", title="Wizard", url="u1", track="Other", level="Mid")]
    calls.clear()
    llm.refine(again, cache)
    assert again[0].track == "ML & Data" and not calls


def test_llm_failure_is_harmless(monkeypatch):
    def boom(*a):
        raise TimeoutError("api down")
    monkeypatch.setattr(llm, "_call", boom)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    jobs = [Job(company="X", title="Wizard", url="u1", track="Other", level="Mid")]
    assert llm.refine(jobs, {}, log=lambda *_: None) == 0
    assert jobs[0].track == "Other"
