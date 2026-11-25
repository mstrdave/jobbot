import json
import shutil
from pathlib import Path
from types import SimpleNamespace

from jobbot import cli, config, db, sources
from jobbot.ai import FitAssessment
from jobbot.models import Job

ROOT = Path(__file__).parents[1]


class FakeAssistant:
    def score_many(self, jobs, workers=4, on_done=None):
        out = []
        for j in jobs:
            fit = FitAssessment(fit_score=88 if "Backend" in j["title"] else 40, level_fit="good",
                                matched_skills=["Python"], missing_skills=[], salary_estimate="$120k",
                                why="Good match.", red_flags=[])
            usage = SimpleNamespace(input_tokens=1000, output_tokens=200)
            out.append((j, fit, usage, None))
        return out


def fake_fetch(_sources, _adzuna):
    return [
        Job("gh:a:1", "lever", "Acme", "Software Engineer, Backend", "Dallas, TX", "https://x/1",
            salary_min=110000, salary_max=140000, salary_text="$110,000 - $140,000"),
        Job("gh:a:2", "lever", "Acme", "Software Engineer, Data", "Remote - US", "https://x/2"),
        Job("gh:a:3", "lever", "Acme", "Software Engineer", "Irving, TX", "https://x/3",
            salary_min=55000, salary_max=70000),
        Job("gh:a:4", "lever", "Acme", "Senior Software Engineer", "Dallas, TX", "https://x/4"),
        Job("gh:a:5", "lever", "Acme", "Software Engineer", "Toronto, Canada", "https://x/5"),
    ], []


def test_run_filters_scores_and_ranks(tmp_path, monkeypatch, capsys):
    shutil.copy(ROOT / "config.example.toml", tmp_path / "config.toml")
    cfg = config.load(tmp_path)
    monkeypatch.setattr(sources, "fetch_all", fake_fetch)
    monkeypatch.setattr(cli, "_assistant", lambda _cfg: FakeAssistant())
    args = SimpleNamespace(no_ai=False, limit=None, min_score=0, top=10)
    cli.cmd_run(cfg, args)

    con = db.connect(cfg.db_path)
    rows = {r["key"]: r for r in con.execute("select * from jobs")}
    assert set(rows) == {"gh:a:1", "gh:a:2", "gh:a:3"}  # senior and Canada never stored
    assert rows["gh:a:3"]["status"] == "skipped"  # below the pay floor
    assert rows["gh:a:1"]["score"] == 88 and rows["gh:a:2"]["score"] == 40
    assert json.loads(rows["gh:a:1"]["assessment"])["why"] == "Good match."
    ranked = db.ranked(con)
    assert [r["key"] for r in ranked] == ["gh:a:1", "gh:a:2"]

    # A second run finds nothing new and spends nothing.
    cli.cmd_run(cfg, args)
    assert con.execute("select count(*) from jobs").fetchone()[0] == 3
    assert "Scoring" not in capsys.readouterr().out.split("Fetching job boards...")[-1]


def test_status_changes(tmp_path):
    con = db.connect(tmp_path / "j.db")
    db.upsert(con, Job("k1", "s", "C", "T", "Dallas", "u"))
    jid = con.execute("select id from jobs").fetchone()[0]
    db.set_status(con, jid, "applied")
    row = db.get(con, jid)
    assert row["status"] == "applied" and row["applied_at"]
    try:
        db.set_status(con, jid, "ghosted")
        raise AssertionError("expected ValueError")
    except ValueError:
        pass


def test_assistant_parses_openai_compatible_reply():
    from jobbot.ai import Assistant

    answer = {"fit_score": 130, "level_fit": "good", "matched_skills": ["Python"], "missing_skills": [],
              "salary_estimate": "$100k est.", "why": "Fits.", "red_flags": []}
    reply = {"choices": [{"message": {"content": "<think>hmm</think> " + json.dumps(answer)}}],
             "usage": {"prompt_tokens": 500, "completion_tokens": 80}}
    seen = {}

    def post(payload):
        seen.update(payload)
        return reply

    job = {"description": "Python role", "salary_text": None, "company": "Acme", "title": "SWE",
           "location": "Dallas, TX", "url": "https://x"}
    out, usage = Assistant("resume", "target", post=post).score(job)
    assert out.fit_score == 100 and usage.input_tokens == 500
    assert seen["response_format"]["type"] == "json_schema"
