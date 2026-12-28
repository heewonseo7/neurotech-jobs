"""Core data model shared by fetchers, classifier, state and renderer."""
from __future__ import annotations

import hashlib
from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class Job:
    company: str
    title: str
    url: str
    location: str = ""
    department: str = ""
    description: str = ""          # plain text, used for classification only
    posted_at: str | None = None   # ISO date from the ATS, if it gives one
    remote: bool = False
    source: str = ""               # greenhouse | lever | ... | manual
    source_id: str = ""            # id within the source

    # filled in by the classifier
    track: str = ""
    level: str = ""
    level_unspecified: bool = False
    flags: list[str] = field(default_factory=list)

    # filled in by state tracking
    first_seen: str = ""
    last_seen: str = ""
    closed_at: str | None = None
    # True when the job was already open the first time we fetched its company,
    # so first_seen says nothing about when it was posted.
    baseline: bool = False

    @property
    def id(self) -> str:
        """Stable id. Prefer the ATS id, fall back to company+title+url."""
        if self.source and self.source_id:
            raw = f"{self.source}:{self.company}:{self.source_id}"
        else:
            raw = f"{self.company}|{self.title}|{self.url}".lower()
        return hashlib.sha1(raw.encode()).hexdigest()[:12]

    @property
    def active(self) -> bool:
        return self.closed_at is None

    def to_dict(self, include_description: bool = False) -> dict[str, Any]:
        d = asdict(self)
        d["id"] = self.id
        if not self.level_unspecified:
            d.pop("level_unspecified")
        if not include_description:
            d.pop("description", None)
        return d

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Job":
        known = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in d.items() if k in known})
