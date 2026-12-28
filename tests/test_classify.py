import pytest

from ntj.classify import classify, is_listed, min_years_required
from ntj.models import Job


def job(title, desc="", dept="", loc=""):
    return classify(Job(company="X", title=title, url="https://x", description=desc,
                        department=dept, location=loc))


@pytest.mark.parametrize("title,track", [
    ("Software Engineer Intern, BCI Applications", "Software"),
    ("Machine Learning Engineer", "ML & Data"),
    ("Applied AI Scientist, Language + Context", "ML & Data"),
    ("Senior Data Platform Architect (BCI & Neuroscience)", "Software"),
    ("Electrical Engineer, Implant Embedded Systems", "Hardware & Embedded"),
    ("Firmware Engineer", "Hardware & Embedded"),
    ("Digital IC Design Engineer Intern", "Hardware & Embedded"),
    ("Research Technician", "Neuroscience & Research"),
    ("Mixed Signal IC Design Engineer", "Hardware & Embedded"),
    ("Mechanical Engineer, Implant", "Mechanical & Manufacturing"),
    ("Microfabrication Engineer", "Mechanical & Manufacturing"),
    ("Senior Clinical Research Associate", "Clinical & Regulatory"),
    ("Field BCI Specialist - Buffalo, NY", "Clinical & Regulatory"),
    ("Neurosurgical Robot Operator", "Clinical & Regulatory"),
    ("Research Scientist, BCI", "Neuroscience & Research"),
    ("Neuroengineer, Next Gen", "Neuroscience & Research"),
    ("Histopathology Specialist", "Neuroscience & Research"),
    ("Product Manager, BCI", "Product & Design"),
    ("Interaction Designer", "Product & Design"),
    ("Manager, Workplace Experience", "Business & Ops"),
    ("Director of IT & Cybersecurity", "Business & Ops"),
    ("Controller", "Business & Ops"),
])
def test_track(title, track):
    assert job(title).track == track


@pytest.mark.parametrize("title,desc,level", [
    ("Software Engineer Intern", "", "Intern"),
    ("Summer 2027 Research Co-op", "", "Intern"),
    ("Postdoctoral Fellow, Neural Decoding", "", "Postdoc"),
    ("New Grad Software Engineer", "", "Entry"),
    ("Software Engineer I", "", "Entry"),
    ("Software Engineer II", "", "Mid"),
    ("Senior Firmware Engineer", "", "Senior"),
    ("Sr. Manager, Clinical Development", "", "Senior"),
    ("BCI Software Team Lead", "", "Senior"),
    ("Machine Learning Engineer", "3+ years of experience", "Mid"),
    ("Machine Learning Engineer", "8+ years of experience", "Senior"),
    ("Electrical Engineer", "0-2 years experience", "Entry"),
    ("Electrical Engineer", "Recent graduates welcome", "Entry"),
    ("Electrical Engineer", "", "Mid"),
    ("Veterinary Pathologist", "1 year of experience", "Mid"),
    ("Neurosurgeon Resident", "0-1 years required", "Mid"),
    ("Senior Research Assistant", "", "Senior"),
    ("Software Engineer", "5+ years of experience required. One-time bonus after 1 year.", "Mid"),
    ("Firmware Engineer", "8 years of embedded development experience. 1 year warranty.", "Senior"),
])
def test_level(title, desc, level):
    assert job(title, desc).level == level


def test_flags():
    assert "no_sponsorship" in job("ML Engineer", "We are unable to sponsor visas.").flags
    assert "no_sponsorship" in job("ML Engineer", "No visa sponsorship is available.").flags
    assert "us_citizen" in job("EE", "U.S. citizenship required.").flags
    assert "us_citizen" in job("EE", "Must be a US citizen").flags
    assert "phd" in job("Scientist", "PhD required in neuroscience").flags
    assert "remote" in job("SWE", loc="Remote, USA").flags
    clean = job("SWE", "We sponsor visas and love remote-friendly teams.").flags
    assert "no_sponsorship" not in clean


def test_listing_rules():
    assert not is_listed(job("General Application"))
    assert not is_listed(job("Controller"))
    assert is_listed(job("Controller"), include_all=True)
    assert is_listed(job("Firmware Engineer"))


def test_min_years():
    assert min_years_required("5+ years, ideally 7 years") == 5
    assert min_years_required("no numbers") is None
    assert min_years_required("founded 100 years ago") is None
    assert min_years_required("Anniversary bonus after 1 year.") is None
    assert min_years_required("0–2 years of relevant experience") == 0


def test_hybrid_is_not_remote_unless_a_remote_location_is_offered():
    role = Job(company="Acme", title="Scientist", url="https://x", remote=True,
               location="Cambridge, MA - Hybrid")
    assert "remote" not in classify(role).flags
    role.location += " / United States - Remote"
    assert "remote" in classify(role).flags


def test_unknown_level_survives_storage_without_changing_feed_bucket():
    role = job("Firmware Engineer")
    assert role.level == "Mid" and role.level_unspecified
    assert Job.from_dict(role.to_dict()).level_unspecified
    assert not job("Firmware Engineer", "3 years of experience").level_unspecified
