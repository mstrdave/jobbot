"""Job sources: public Greenhouse, Lever and Ashby boards, plus the optional Adzuna API.

All of these are official public JSON endpoints meant for listing jobs, so there is no scraping or login.
"""

from __future__ import annotations

import json
import os
import urllib.parse
import urllib.request
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor

from .filters import parse_salary, strip_html
from .models import Job

UA = {"User-Agent": "jobbot/0.1 (personal job search)"}


def get_json(url: str, timeout: float = 30):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
        return json.load(r)


# ---- Greenhouse ---------------------------------------------------------------------------------

def greenhouse(slug: str) -> list[Job]:
    data = get_json(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs")
    company = slug
    jobs = []
    for j in data.get("jobs", []):
        company = j.get("company_name") or company
        loc = (j.get("location") or {}).get("name", "")
        jobs.append(Job(
            key=f"gh:{slug}:{j['id']}", source="greenhouse", company=company, title=j["title"].strip(),
            location=loc, url=j.get("absolute_url", ""), remote="remote" in loc.lower(),
            posted=(j.get("updated_at") or "")[:10], extra={"slug": slug, "id": j["id"]},
        ))
    return jobs


def greenhouse_detail(job: Job) -> None:
    """Fill description and pay for one job (the list endpoint omits them)."""
    d = get_json(f"https://boards-api.greenhouse.io/v1/boards/{job.extra['slug']}/jobs/{job.extra['id']}"
                 "?pay_transparency=true")
    job.description = strip_html(d.get("content", ""))
    ranges = d.get("pay_input_ranges") or []
    usd = [r for r in ranges if (r.get("currency_type") or "USD") == "USD"
           and 0 < r.get("min_cents", 0) <= r.get("max_cents", 0) <= 200_000_000]  # drop malformed ranges
    if usd:
        lo = min(r["min_cents"] for r in usd) / 100
        hi = max(r["max_cents"] for r in usd) / 100
        job.salary_min, job.salary_max = lo, hi
        job.salary_text = f"${lo:,.0f} - ${hi:,.0f}"
    else:
        job.salary_min, job.salary_max = parse_salary(job.description)
        if job.salary_max:
            job.salary_text = f"${job.salary_min:,.0f} - ${job.salary_max:,.0f} (from description)"


# ---- Lever --------------------------------------------------------------------------------------

def lever(slug: str) -> list[Job]:
    data = get_json(f"https://api.lever.co/v0/postings/{slug}?mode=json")
    jobs = []
    for j in data:
        cats = j.get("categories") or {}
        loc = cats.get("location") or ", ".join(cats.get("allLocations") or [])
        desc = j.get("descriptionPlain", "") + "\n" + "\n".join(
            f"{li.get('text', '')}\n{strip_html(li.get('content', ''))}" for li in j.get("lists", []))
        job = Job(
            key=f"lv:{slug}:{j['id']}", source="lever", company=slug.title(), title=j["text"].strip(),
            location=loc, url=j.get("hostedUrl", ""),
            remote=(j.get("workplaceType") == "remote") or "remote" in loc.lower(), description=desc.strip(),
        )
        sr = j.get("salaryRange") or {}
        if sr.get("min") and (sr.get("currency") or "USD") == "USD":
            mult = 2080 if "hour" in (sr.get("interval") or "") else 1
            job.salary_min, job.salary_max = sr["min"] * mult, sr["max"] * mult
            job.salary_text = f"${job.salary_min:,.0f} - ${job.salary_max:,.0f}"
        else:
            job.salary_min, job.salary_max = parse_salary(desc)
        jobs.append(job)
    return jobs


# ---- Ashby --------------------------------------------------------------------------------------

def ashby(slug: str) -> list[Job]:
    data = get_json(f"https://api.ashbyhq.com/posting-api/job-board/{slug}?includeCompensation=true")
    jobs = []
    for j in data.get("jobs", []):
        locs = [j.get("location") or ""] + [s.get("location", "") for s in j.get("secondaryLocations") or []]
        loc = " / ".join(x for x in locs if x)
        job = Job(
            key=f"ab:{slug}:{j['id']}", source="ashby", company=slug.title(), title=j["title"].strip(),
            location=loc, url=j.get("jobUrl", ""),
            # 'isRemote' is also true for hybrid roles, so trust workplaceType when it is present.
            remote=(j.get("workplaceType") == "Remote") or (j.get("workplaceType") is None and bool(j.get("isRemote"))),
            description=j.get("descriptionPlain", ""), posted=(j.get("publishedAt") or "")[:10],
        )
        comp = j.get("compensation") or {}
        salary = [c for c in comp.get("summaryComponents") or []
                  if c.get("compensationType") == "Salary" and (c.get("currencyCode") or "USD") == "USD"]
        if salary and salary[0].get("minValue"):
            job.salary_min, job.salary_max = salary[0]["minValue"], salary[0].get("maxValue") or salary[0]["minValue"]
            job.salary_text = comp.get("compensationTierSummary") or f"${job.salary_min:,.0f} - ${job.salary_max:,.0f}"
        else:
            job.salary_min, job.salary_max = parse_salary(job.description)
        jobs.append(job)
    return jobs


# ---- Adzuna (optional, needs a free key) --------------------------------------------------------

def adzuna(cfg: dict) -> list[Job]:
    app_id, app_key = os.environ.get("ADZUNA_APP_ID"), os.environ.get("ADZUNA_APP_KEY")
    if not (app_id and app_key):
        return []
    jobs: dict[str, Job] = {}
    for q in cfg.get("queries", []):
        params = urllib.parse.urlencode({
            "app_id": app_id, "app_key": app_key, "what": q, "where": cfg.get("where", "Dallas, Texas"),
            "distance": cfg.get("distance_km", 60), "results_per_page": 50, "max_days_old": 30,
            "content-type": "application/json",
        })
        data = get_json(f"https://api.adzuna.com/v1/api/jobs/us/search/1?{params}")
        for j in data.get("results", []):
            key = f"az:{j['id']}"
            job = Job(
                key=key, source="adzuna", company=(j.get("company") or {}).get("display_name", "?"),
                title=strip_html(j.get("title", "")), location=(j.get("location") or {}).get("display_name", ""),
                url=j.get("redirect_url", ""), description=strip_html(j.get("description", "")),
                posted=(j.get("created") or "")[:10],
            )
            if j.get("salary_min"):
                job.salary_min, job.salary_max = j["salary_min"], j.get("salary_max") or j["salary_min"]
                predicted = j.get("salary_is_predicted") in (1, "1")
                job.salary_text = f"${job.salary_min:,.0f} - ${job.salary_max:,.0f}" + (
                    " (Adzuna estimate)" if predicted else "")
            jobs[key] = job
    return list(jobs.values())


# ---- Fetch everything ---------------------------------------------------------------------------

def fetch_all(sources: dict, adzuna_cfg: dict) -> tuple[list[Job], list[str]]:
    """Return (jobs, errors). One failing board never stops the run."""
    tasks = [(greenhouse, s) for s in sources.get("greenhouse", [])]
    tasks += [(lever, s) for s in sources.get("lever", [])]
    tasks += [(ashby, s) for s in sources.get("ashby", [])]
    jobs: list[Job] = []
    errors: list[str] = []

    def run(task):
        fn, slug = task
        try:
            return fn(slug), None
        except Exception as e:  # noqa: BLE001 - report and continue
            return [], f"{fn.__name__}:{slug}: {e}"

    with ThreadPoolExecutor(12) as ex:
        for found, err in ex.map(run, tasks):
            jobs.extend(found)
            if err:
                errors.append(err)
    try:
        jobs.extend(adzuna(adzuna_cfg))
    except Exception as e:  # noqa: BLE001
        errors.append(f"adzuna: {e}")
    return jobs, errors


def fill_details(jobs: Iterable[Job]) -> list[str]:
    """Greenhouse needs one extra call per job for pay and description; do it only for survivors."""
    todo = [j for j in jobs if j.source == "greenhouse" and not j.description]
    errors: list[str] = []

    def run(job):
        try:
            greenhouse_detail(job)
        except Exception as e:  # noqa: BLE001
            errors.append(f"{job.key}: {e}")

    with ThreadPoolExecutor(12) as ex:
        list(ex.map(run, todo))
    return errors
