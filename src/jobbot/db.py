"""SQLite storage: every job seen, its AI assessment and your application status."""

from __future__ import annotations

import json
import sqlite3
from datetime import date
from pathlib import Path

from .models import Job

STATUSES = ["new", "shortlisted", "applied", "interviewing", "offer", "rejected", "skipped"]

SCHEMA = """
create table if not exists jobs (
  id integer primary key autoincrement,
  key text unique not null,
  source text, company text, title text, location text, url text, remote integer,
  salary_min real, salary_max real, salary_text text,
  description text, posted text,
  first_seen text, last_seen text,
  score integer, assessment text,
  status text not null default 'new',
  applied_at text, notes text default ''
);
"""


def connect(path: Path) -> sqlite3.Connection:
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    return con


def upsert(con: sqlite3.Connection, job: Job) -> bool:
    """Insert or refresh a job. Returns True if it is new."""
    today = date.today().isoformat()
    cur = con.execute("select id from jobs where key = ?", (job.key,))
    if cur.fetchone():
        con.execute(
            """update jobs set title=?, location=?, url=?, salary_min=coalesce(?, salary_min),
               salary_max=coalesce(?, salary_max), salary_text=case when ?<>'' then ? else salary_text end,
               last_seen=? where key=?""",
            (job.title, job.location, job.url, job.salary_min, job.salary_max, job.salary_text, job.salary_text,
             today, job.key))
        return False
    con.execute(
        """insert into jobs (key, source, company, title, location, url, remote, salary_min, salary_max,
           salary_text, description, posted, first_seen, last_seen)
           values (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (job.key, job.source, job.company, job.title, job.location, job.url, int(job.remote), job.salary_min,
         job.salary_max, job.salary_text, job.description, job.posted, today, today))
    return True


def known_keys(con: sqlite3.Connection) -> set[str]:
    return {r[0] for r in con.execute("select key from jobs")}


def unscored(con: sqlite3.Connection, limit: int) -> list[sqlite3.Row]:
    # Highest posted pay first, unknown pay after, so the budget goes to the best-paying jobs.
    return con.execute(
        "select * from jobs where score is null and status='new' order by salary_max is null, salary_max desc, id "
        "limit ?", (limit,)).fetchall()


def save_score(con: sqlite3.Connection, job_id: int, score: int, assessment: dict) -> None:
    con.execute("update jobs set score=?, assessment=? where id=?", (score, json.dumps(assessment), job_id))


def get(con: sqlite3.Connection, job_id: int) -> sqlite3.Row | None:
    return con.execute("select * from jobs where id=?", (job_id,)).fetchone()


def set_status(con: sqlite3.Connection, job_id: int, status: str) -> None:
    if status not in STATUSES:
        raise ValueError(f"status must be one of {', '.join(STATUSES)}")
    applied = date.today().isoformat() if status == "applied" else None
    con.execute("update jobs set status=?, applied_at=coalesce(?, applied_at) where id=?", (status, applied, job_id))


def ranked(con: sqlite3.Connection, min_score: int = 0, status: str | None = None, limit: int = 50):
    q = "select * from jobs where score is not null and score >= ?"
    args: list = [min_score]
    if status:
        q += " and status = ?"
        args.append(status)
    else:
        q += " and status not in ('skipped', 'rejected')"
    q += " order by score desc, coalesce(salary_max, 0) desc limit ?"
    args.append(limit)
    return con.execute(q, args).fetchall()
