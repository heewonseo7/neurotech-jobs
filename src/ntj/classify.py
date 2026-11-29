"""Rule-based job classification: track, level, and flags.

Rules run first because they are free, fast and testable. Anything they
cannot place ends up as track "Other", and the optional LLM pass
(llm.py) gets a second look at those.
"""
from __future__ import annotations

import re

from .models import Job

TRACKS = [
    "Software",
    "ML & Data",
    "Hardware & Embedded",
    "Mechanical & Manufacturing",
    "Neuroscience & Research",
    "Clinical & Regulatory",
    "Product & Design",
    "Business & Ops",
    "Other",
]

LEVELS = ["Intern", "Entry", "Mid", "Senior", "Postdoc"]

# Tracks hidden from the README unless a company sets include_all
HIDDEN_TRACKS = {"Business & Ops"}


def _rx(*words: str) -> re.Pattern:
    return re.compile(r"\b(?:" + "|".join(words) + r")\b", re.I)


# Order matters: the first match on the title wins.
TRACK_RULES: list[tuple[str, re.Pattern]] = [
    # sales and finance titles that would otherwise match a technical word below
    ("Business & Ops", _rx(r"territory manager", r"account (?:manager|executive)",
                           r"sales", r"bookkeep\w*")),
    ("ML & Data", _rx(r"machine learning", r"ml", r"ai", r"deep learning",
                      r"data scien\w*", r"data engineer\w*", r"decod\w*",
                      r"computational", r"applied scientist", r"applied ai",
                      r"statistic\w*", r"signal processing", r"algorithm\w*")),
    ("Software", _rx(r"software", r"full[- ]?stack", r"back[- ]?end", r"front[- ]?end",
                     r"devops", r"sre", r"site reliability", r"platform engineer",
                     r"web", r"ios", r"android", r"cloud", r"infrastructure",
                     r"data platform", r"programmer", r"developer")),
    ("Hardware & Embedded", _rx(r"electrical", r"electronics?", r"firmware", r"embedded",
                                r"asic", r"fpga", r"pcb", r"analog", r"mixed[- ]signal",
                                r"rf", r"hardware", r"circuit", r"silicon", r"soc",
                                r"systems? engineer", r"test engineer", r"wireless")),
    ("Mechanical & Manufacturing", _rx(r"mechanical", r"manufactur\w*", r"process engineer",
                                       r"microfab\w*", r"fabrication", r"materials?",
                                       r"robotics?", r"packaging", r"equipment engineer",
                                       r"supplier quality", r"technician", r"machinist",
                                       r"prototyping", r"r&d engineer")),
    ("Clinical & Regulatory", _rx(r"clinical", r"regulatory", r"quality", r"v&v",
                                  r"verification", r"validation", r"field bci",
                                  r"medical affairs", r"cra", r"study", r"trial",
                                  r"implant specialist", r"neurosurg\w*", r"nurse",
                                  r"reimbursement", r"market access", r"compliance")),
    ("Neuroscience & Research", _rx(r"neuro\w*", r"research", r"scientist", r"postdoc\w*",
                                    r"post-doc\w*", r"histo\w*", r"patholog\w*",
                                    r"preclinical", r"animal", r"surgical", r"lab manager",
                                    r"electrophysiolog\w*", r"bci engineer")),
    ("Product & Design", _rx(r"product manager", r"product management", r"designer",
                             r"design", r"ux", r"ui", r"user research\w*",
                             r"program manager", r"project manager", r"product operations")),
    ("Business & Ops", _rx(r"hr", r"human resources", r"people", r"talent", r"recruit\w*",
                           r"finance", r"financial", r"accountant", r"accounting",
                           r"controller", r"legal", r"counsel", r"paralegal",
                           r"marketing", r"communications", r"sales", r"business development",
                           r"facilities", r"workplace", r"office", r"executive assistant",
                           r"administrative", r"it", r"cybersecurity", r"security",
                           r"ehs", r"operations", r"logistics", r"procurement",
                           r"purchasing", r"buyer", r"territory manager",
                           r"account (?:manager|executive)", r"bookkeep\w*", r"construction", r"epc", r"chef",
                           r"janitor\w*", r"receptionist", r"payroll")),
]

INTERN_RX = _rx(r"intern", r"internship", r"co-?op", r"summer 20\d\d", r"fall 20\d\d",
                r"spring 20\d\d", r"student")
POSTDOC_RX = _rx(r"postdoc\w*", r"post-doc\w*", r"postdoctoral")
ENTRY_RX = re.compile(
    r"\b(?:new grad\w*|university grad\w*|recent grad\w*|entry[- ]level|early career|"
    r"junior|jr\.?|associate engineer|research assistant|apprentice|graduate engineer)\b"
    r"|\b(?:engineer|scientist|developer|technician)\s+I\b(?!I)"
    r"|\(IC1\)|\bIC1\b",
    re.I,
)
SENIOR_RX = re.compile(
    r"\b(?:senior|sr\.?|staff|principal|lead|manager|director|head|vp|"
    r"vice president|chief|architect|distinguished)\b"
    r"|\b(?:engineer|scientist)\s+(?:III|IV|V)\b|\bIC[4-9]\b",
    re.I,
)
YEARS_RX = re.compile(r"\b(\d{1,2})\s*\+?\s*(?:-\s*\d{1,2}\s*)?years?", re.I)

GENERAL_RX = re.compile(
    r"general application|expression of interest|talent (?:pool|community)|"
    r"don.?t see (?:a|the|a direct) (?:role|fit)|future opportunities|open application|"
    r"pitch us a role|good fit for", re.I)

FLAG_RULES: dict[str, re.Pattern] = {
    "no_sponsorship": re.compile(
        r"(?:unable|not able|cannot|can ?not|will not|won.?t|does not|do not)\s+"
        r"(?:to\s+)?(?:\w+\s+){0,2}sponsor|no (?:visa )?sponsorship|"
        r"without (?:the need for )?(?:visa )?sponsorship", re.I),
    "us_citizen": re.compile(
        r"(?:u\.?s\.?|united states) citizen(?:ship)? (?:is )?(?:required|only)|"
        r"must be a (?:u\.?s\.?|united states) citizen|"
        r"requires? (?:u\.?s\.?|united states) citizenship|security clearance", re.I),
    "phd": re.compile(r"ph\.?d\.?\s*(?:is\s+)?required|must (?:have|hold) a ph\.?d", re.I),
}


def classify_track(job: Job) -> str:
    for text in (job.title, job.department):
        if not text:
            continue
        for track, rx in TRACK_RULES:
            if rx.search(text):
                return track
    return "Other"


def min_years_required(description: str) -> int | None:
    """Smallest 'N years' figure in the description, ignoring silly values."""
    vals = [int(m.group(1)) for m in YEARS_RX.finditer(description or "")]
    vals = [v for v in vals if 0 <= v <= 20]
    return min(vals) if vals else None


def classify_level(job: Job) -> str:
    t = job.title
    if POSTDOC_RX.search(t):
        return "Postdoc"
    if INTERN_RX.search(t):
        return "Intern"
    if ENTRY_RX.search(t):
        return "Entry"
    if SENIOR_RX.search(t):
        return "Senior"
    years = min_years_required(job.description)
    if years is not None:
        if years <= 1:
            return "Entry"
        if years >= 6:
            return "Senior"
    if re.search(r"\b(?:new grad\w*|recent graduates?|entry[- ]level)\b",
                 job.description or "", re.I):
        return "Entry"
    return "Mid"


def classify_flags(job: Job) -> list[str]:
    text = f"{job.title}\n{job.description}"
    flags = [name for name, rx in FLAG_RULES.items() if rx.search(text)]
    if job.remote or re.search(r"\bremote\b", job.location or "", re.I):
        flags.append("remote")
    if GENERAL_RX.search(job.title):
        flags.append("general")
    return flags


def classify(job: Job) -> Job:
    job.track = classify_track(job)
    job.level = classify_level(job)
    job.flags = classify_flags(job)
    return job


def is_listed(job: Job, include_all: bool = False) -> bool:
    """Whether a job belongs in the README."""
    if "general" in job.flags:
        return False
    if job.track in HIDDEN_TRACKS and not include_all:
        return False
    return True
