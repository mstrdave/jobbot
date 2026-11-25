"""Cheap rule-based filtering and salary parsing, run before any AI call."""

from __future__ import annotations

import html
import re

from .models import Job

FOREIGN = ["canada", "toronto", "vancouver", "uk", "united kingdom", "london", "emea", "europe", "germany",
           "berlin", "ireland", "dublin", "france", "paris", "netherlands", "amsterdam", "spain", "poland",
           "india", "bangalore", "bengaluru", "apac", "japan", "tokyo", "singapore", "australia", "sydney",
           "brazil", "mexico", "latam", "israel", "korea", "philippines", "costa rica", "argentina", "colombia"]
US_MARKERS = ["us", "usa", "u.s.", "united states", "america", "americas", "north america", "anywhere"]

_MONEY = re.compile(r"\$\s?(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?\s?[kK]\b|\d+(?:\.\d+)?)")


def _has(text: str, term: str) -> bool:
    term = term.strip().rstrip(",")
    return re.search(rf"(?<![a-z0-9]){re.escape(term)}(?![a-z0-9])", text) is not None


def strip_html(text: str) -> str:
    text = html.unescape(text or "")
    text = re.sub(r"<(br|/p|/li|/h\d)[^>]*>", "\n", text, flags=re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    return re.sub(r"[ \t]+", " ", re.sub(r"\n\s*\n+", "\n", text)).strip()


def parse_salary(text: str) -> tuple[float | None, float | None]:
    """Find an annual USD range like '$120,000 - $150,000', '$120K–$150K' or '$55/hour'."""
    values = []
    for m in _MONEY.finditer(text or ""):
        raw = m.group(1).replace(",", "").replace(" ", "")
        mult = 1000 if raw.lower().endswith("k") else 1
        num = float(raw.rstrip("kK")) * mult
        tail = text[m.end(): m.end() + 15].lower()
        if num < 500 and ("hour" in tail or "/hr" in tail or "hr" in tail):
            num *= 2080
        if 30_000 <= num <= 1_000_000:
            values.append(num)
    if not values:
        return None, None
    pair = values[:2]
    return min(pair), max(pair)


def location_ok(job: Job, search: dict) -> bool:
    loc = job.location.lower()
    if any(_has(loc, c) for c in search["locations"]):
        return True
    if not search.get("include_remote", True):
        return False
    if not (job.remote or "remote" in loc or "anywhere" in loc):
        return False
    foreign = any(_has(loc, f) for f in FOREIGN)
    us = any(_has(loc, u) for u in US_MARKERS)
    return us or not foreign


def title_ok(title: str, search: dict) -> bool:
    t = title.lower()
    return any(_has(t, w) for w in search["title_include"]) and not any(_has(t, w) for w in search["title_exclude"])


def salary_ok(job: Job, search: dict) -> bool:
    if job.salary_max is None:
        return search.get("keep_unknown_salary", True)
    return job.salary_max >= search["min_salary"]


def prefilter(job: Job, search: dict) -> bool:
    return title_ok(job.title, search) and location_ok(job, search)
