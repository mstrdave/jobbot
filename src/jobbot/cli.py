"""jobbot command line.

  jobbot run              fetch jobs, filter, score new ones with the LLM, show the best
  jobbot list             ranked matches (--min-score, --status)
  jobbot show ID          full details for one job
  jobbot draft ID         tailored cover letter and talking points, saved to applications/
  jobbot apply ID         draft if needed, copy the cover letter, open the application page
  jobbot mark ID STATUS   new | shortlisted | applied | interviewing | offer | rejected | skipped
  jobbot report           open an HTML table of matches in your browser
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import webbrowser

from . import config, db, filters, sources
from .models import Job


def _money(v) -> str:
    return f"${v / 1000:.0f}k" if v else "?"


def _row_line(r) -> str:
    a = json.loads(r["assessment"] or "{}")
    pay = f"{_money(r['salary_min'])}-{_money(r['salary_max'])}" if r["salary_max"] else a.get("salary_estimate", "?")
    return (f"#{r['id']:<5} {r['score']:>3}  {r['title'][:46]:<46}  {r['company'][:16]:<16}  "
            f"{pay[:22]:<22}  {r['status']}")


def _print_ranked(rows) -> None:
    if not rows:
        print("No scored matches yet. Run: jobbot run")
        return
    print(f"{'#':<6} {'fit':>3}  {'title':<46}  {'company':<16}  {'pay':<22}  status")
    for r in rows:
        print(_row_line(r))


def _assistant(cfg):
    from .ai import Assistant, resume_text  # imported lazily so 'list' works without the SDK configured
    return Assistant(resume_text(cfg.profile["resume"]), cfg.profile.get("target", ""))


def cmd_run(cfg, args) -> None:
    con = db.connect(cfg.db_path)
    print("Fetching job boards...")
    jobs, errors = sources.fetch_all(cfg.sources, cfg.adzuna)
    boards = sum(len(cfg.sources.get(k, [])) for k in ("greenhouse", "lever", "ashby"))
    adz = " + Adzuna" if any(j.source == "adzuna" for j in jobs) else ""
    print(f"  {len(jobs)} postings from {boards} company boards{adz}")
    known = db.known_keys(con)
    fresh = [j for j in jobs if j.key not in known and filters.prefilter(j, cfg.search)]
    errors += sources.fill_details(fresh)
    keep = [j for j in fresh if filters.salary_ok(j, cfg.search)]
    for j in jobs:
        if j.key in known:
            db.upsert(con, j)  # refresh last_seen
    for j in fresh:
        db.upsert(con, j)
        if j not in keep:  # remember it so pay isn't fetched again next run
            con.execute("update jobs set status='skipped' where key=?", (j.key,))
    con.commit()
    print(f"  {len(fresh)} new jobs match title and location; {len(keep)} pass the pay floor "
          f"(${cfg.search['min_salary']:,})")
    for e in errors[:8]:
        print(f"  warning: {e}")

    if not args.no_ai:
        limit = args.limit or cfg.search.get("max_ai_scores_per_run", 60)
        # Spend the scoring budget on DFW jobs first, then the best-paying remote ones.
        local = lambda r: filters.location_ok(  # noqa: E731
            Job(r["key"], "", "", "", r["location"] or "", ""), {**cfg.search, "include_remote": False})
        todo = sorted(db.unscored(con, 100_000), key=lambda r: (not local(r), r["salary_max"] is None,
                                                                -(r["salary_max"] or 0)))[:limit]
        if todo:
            from .ai import MODEL, cost_usd
            print(f"Scoring {len(todo)} jobs with {MODEL}...")
            total = 0.0
            done = 0

            def progress(result):
                nonlocal done
                done += 1
                print(f"\r  {done}/{len(todo)}", end="", flush=True)

            for job, out, usage, err in _assistant(cfg).score_many(todo, on_done=progress):
                if err:
                    print(f"\n  could not score #{job['id']} {job['title']}: {err}")
                    continue
                db.save_score(con, job["id"], out.fit_score, out.model_dump())
                total += cost_usd(usage)
            con.commit()
            print(f"\n  done, about ${total:.2f}")
    print()
    _print_ranked(db.ranked(con, min_score=args.min_score, limit=args.top))


def cmd_list(cfg, args) -> None:
    con = db.connect(cfg.db_path)
    _print_ranked(db.ranked(con, min_score=args.min_score, status=args.status, limit=args.top))


def _need(con, job_id):
    row = db.get(con, job_id)
    if not row:
        sys.exit(f"No job #{job_id}. Run: jobbot list")
    return row


def cmd_show(cfg, args) -> None:
    con = db.connect(cfg.db_path)
    r = _need(con, args.id)
    a = json.loads(r["assessment"] or "{}")
    print(f"#{r['id']}  {r['title']}  at {r['company']}\n{r['location']}\n{r['url']}")
    print(f"Pay: {r['salary_text'] or a.get('salary_estimate', 'unknown')}   Status: {r['status']}")
    if a:
        print(f"\nFit {r['score']}/100 ({a['level_fit']}): {a['why']}")
        print(f"Matched: {', '.join(a['matched_skills'])}")
        print(f"Missing: {', '.join(a['missing_skills']) or 'none'}")
        if a["red_flags"]:
            print(f"Red flags: {', '.join(a['red_flags'])}")
    print("\n" + (r["description"] or "")[:1500] + ("..." if len(r["description"] or "") > 1500 else ""))


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:60]


def _draft_path(cfg, r):
    return cfg.applications_dir / f"{r['id']}-{_slug(r['company'])}-{_slug(r['title'])}.md"


def _write_draft(cfg, r):
    kit = _assistant(cfg).draft(r)
    cfg.applications_dir.mkdir(exist_ok=True)
    path = _draft_path(cfg, r)
    path.write_text(
        f"# {r['title']} at {r['company']}\n\n{r['url']}\n\n## Cover letter\n\n{kit.cover_letter}\n\n"
        f"## Put these at the top of your resume\n\n" + "\n".join(f"- {h}" for h in kit.resume_highlights)
        + f"\n\n## Why this company\n\n{kit.why_this_company}\n\n## Questions to ask\n\n"
        + "\n".join(f"- {q}" for q in kit.questions_to_ask) + "\n", encoding="utf-8")
    return path, kit.cover_letter


def cmd_draft(cfg, args) -> None:
    con = db.connect(cfg.db_path)
    r = _need(con, args.id)
    print(f"Drafting for {r['title']} at {r['company']}...")
    path, _ = _write_draft(cfg, r)
    print(f"Saved {path}")
    print(path.read_text(encoding="utf-8"))


def _copy(text: str) -> bool:
    try:
        subprocess.run("clip", input=text.encode("utf-16"), check=True, shell=True)  # Windows clipboard
        return True
    except Exception:  # noqa: BLE001
        return False


def cmd_apply(cfg, args) -> None:
    con = db.connect(cfg.db_path)
    r = _need(con, args.id)
    path = _draft_path(cfg, r)
    if path.exists():
        letter = path.read_text(encoding="utf-8").split("## Cover letter", 1)[1].split("\n## ", 1)[0].strip()
    else:
        print("No draft yet, writing one...")
        path, letter = _write_draft(cfg, r)
    if _copy(letter):
        print("Cover letter copied to the clipboard.")
    print(f"Draft: {path}\nResume to upload: {cfg.profile['resume']}\nOpening {r['url']}")
    webbrowser.open(r["url"])
    if input("Did you submit the application? [y/N] ").strip().lower() == "y":
        db.set_status(con, r["id"], "applied")
        con.commit()
        print("Marked as applied.")
    else:
        db.set_status(con, r["id"], "shortlisted")
        con.commit()
        print("Kept as shortlisted. Run 'jobbot mark ID applied' when you submit.")


def cmd_mark(cfg, args) -> None:
    con = db.connect(cfg.db_path)
    _need(con, args.id)
    db.set_status(con, args.id, args.status)
    con.commit()
    print(f"#{args.id} is now {args.status}")


def cmd_report(cfg, args) -> None:
    from .report import render
    con = db.connect(cfg.db_path)
    path = cfg.home / "report.html"
    path.write_text(render(db.ranked(con, min_score=args.min_score, limit=500)), encoding="utf-8")
    webbrowser.open(path.as_uri())
    print(f"Opened {path}")


def main(argv=None) -> None:
    p = argparse.ArgumentParser(prog="jobbot", description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--no-ai", action="store_true", help="fetch and filter only")
    r.add_argument("--limit", type=int, help="max jobs to score this run")
    r.add_argument("--min-score", type=int, default=60)
    r.add_argument("--top", type=int, default=20)
    ls = sub.add_parser("list")
    ls.add_argument("--min-score", type=int, default=0)
    ls.add_argument("--status", choices=db.STATUSES)
    ls.add_argument("--top", type=int, default=40)
    for name in ("show", "draft", "apply"):
        sub.add_parser(name).add_argument("id", type=int)
    m = sub.add_parser("mark")
    m.add_argument("id", type=int)
    m.add_argument("status", choices=db.STATUSES)
    rp = sub.add_parser("report")
    rp.add_argument("--min-score", type=int, default=0)
    args = p.parse_args(argv)
    cfg = config.load()
    {"run": cmd_run, "list": cmd_list, "show": cmd_show, "draft": cmd_draft, "apply": cmd_apply,
     "mark": cmd_mark, "report": cmd_report}[args.cmd](cfg, args)


if __name__ == "__main__":
    main()
