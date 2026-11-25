"""Shared data types."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Job:
    key: str  # stable unique id, e.g. "gh:stripe:123456"
    source: str
    company: str
    title: str
    location: str
    url: str
    remote: bool = False
    salary_min: float | None = None
    salary_max: float | None = None
    salary_text: str = ""
    description: str = ""
    posted: str = ""
    extra: dict = field(default_factory=dict)  # source-specific ids needed for a detail fetch
