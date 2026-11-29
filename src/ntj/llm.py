"""Optional LLM pass for jobs the rules could not place.

Only runs when ANTHROPIC_API_KEY is set. Results are cached by job id in
data/classify_cache.json, so each job is sent at most once and daily runs
cost close to nothing.
"""
from __future__ import annotations

import json
import os
import urllib.request

from .classify import LEVELS, TRACKS
from .models import Job

API_URL = "https://api.anthropic.com/v1/messages"
DEFAULT_MODEL = "claude-haiku-5-5"
BATCH_SIZE = 25

PROMPT = """You label job postings at neurotechnology / brain-computer interface companies.

For each job, pick exactly one track from:
{tracks}
and one level from:
{levels}

Guidance:
- "ML & Data" covers neural decoding, signal processing, data science, ML infra.
- "Neuroscience & Research" covers neuroengineers, research scientists, preclinical work.
- "Clinical & Regulatory" covers clinical trials, field clinical roles, quality, regulatory.
- "Business & Ops" covers HR, finance, legal, IT, facilities, marketing, sales.
- Level "Entry" means new grad or under 2 years of experience.

Return only a JSON array, one object per job, in the same order:
[{{"id": "...", "track": "...", "level": "..."}}]

Jobs:
{jobs}"""


def _call(prompt: str, api_key: str, model: str) -> str:
    body = json.dumps({
        "model": model,
        "max_tokens": 4000,
        "messages": [{"role": "user", "content": prompt}],
    }).encode()
    req = urllib.request.Request(API_URL, data=body, method="POST", headers={
        "x-api-key": api_key,
        "anthropic-version": "2023-06-01",
        "content-type": "application/json",
    })
    with urllib.request.urlopen(req, timeout=120) as resp:
        data = json.loads(resp.read())
    return "".join(b.get("text", "") for b in data.get("content", []))


def _parse(text: str) -> list[dict]:
    start, end = text.find("["), text.rfind("]")
    if start == -1 or end == -1:
        return []
    try:
        out = json.loads(text[start:end + 1])
    except json.JSONDecodeError:
        return []
    return [o for o in out if isinstance(o, dict)]


def refine(jobs: list[Job], cache: dict[str, dict], log=print) -> int:
    """Fill in track/level for 'Other' jobs. Returns how many were updated."""
    # Apply cached answers first, even with no key, so results are stable.
    for j in jobs:
        hit = cache.get(j.id)
        if hit and j.track == "Other":
            j.track = hit.get("track", j.track)
            j.level = hit.get("level", j.level)

    api_key = os.environ.get("ANTHROPIC_API_KEY")
    todo = [j for j in jobs if j.track == "Other" and j.id not in cache]
    if not api_key or not todo:
        return 0

    model = os.environ.get("NTJ_MODEL", DEFAULT_MODEL)
    updated = 0
    for i in range(0, len(todo), BATCH_SIZE):
        batch = todo[i:i + BATCH_SIZE]
        listing = "\n".join(
            json.dumps({
                "id": j.id, "company": j.company, "title": j.title,
                "department": j.department, "snippet": j.description[:400],
            }) for j in batch
        )
        prompt = PROMPT.format(tracks=", ".join(TRACKS), levels=", ".join(LEVELS),
                               jobs=listing)
        try:
            answers = _parse(_call(prompt, api_key, model))
        except Exception as e:  # never let the LLM break the daily run
            log(f"  llm: batch failed ({e}); keeping rule-based labels")
            continue
        by_id = {a.get("id"): a for a in answers}
        for j in batch:
            a = by_id.get(j.id)
            if not a or a.get("track") not in TRACKS or a.get("level") not in LEVELS:
                continue
            j.track, j.level = a["track"], a["level"]
            cache[j.id] = {"track": j.track, "level": j.level}
            updated += 1
    return updated
