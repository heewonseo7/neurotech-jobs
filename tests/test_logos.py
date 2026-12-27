from ntj import logos, site


def test_logo_domains_skip_ats_and_sponsor():
    companies = [
        {"name": "Acme", "website": "https://www.acme.test/careers"},
        {"name": "ATS only", "website": "https://jobs.ashbyhq.com/example"},
        {"name": "Verified", "website": "https://boards.greenhouse.io/old",
         "logo_domain": "example.test"},
    ]
    rows = [
        {"kind": "program", "host": "Caltech", "url": "https://sfp.caltech.edu"},
        {"kind": "program", "host": "Yale University", "url": "https://amgenscholars.com/yale"},
        {"kind": "reu", "host": "Unknown", "url": "https://www.nsf.gov/awardsearch"},
    ]
    assert site.logo_domains(companies, rows) == {
        "Acme": "acme.test", "Verified": "example.test",
        "Caltech": "caltech.edu", "Yale University": "yale.edu",
    }


def test_cache_keeps_valid_icons_without_retrying(tmp_path):
    calls = []

    def download(domain):
        calls.append(domain)
        if domain == "broken.test":
            raise OSError("unavailable")
        if domain == "html.test":
            return b"<html>not an icon</html>"
        return b"\x89PNG\r\n\x1a\n" + b"image bytes"

    domains = ["acme.test", "broken.test", "html.test", "../bad"]
    assert logos.refresh(tmp_path, domains, download) == {"acme.test": "acme.test.png"}
    assert set(calls) == {"acme.test", "broken.test", "html.test"}
    calls.clear()
    assert logos.refresh(tmp_path, domains, download) == {"acme.test": "acme.test.png"}
    assert "acme.test" not in calls
