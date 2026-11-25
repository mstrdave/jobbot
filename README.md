# jobbot

Finds well-paying jobs in Dallas–Fort Worth (and remote US jobs) that fit your resume, ranks them with an LLM, and drafts your application. By default the LLM runs locally through Ollama, so scoring is free and your resume never leaves your machine.

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -e .[dev]
copy config.example.toml config.toml   # then set your resume path and targets
ollama pull qwen3:8b

jobbot run            # fetch new jobs, filter, score them, print the best
jobbot report         # ranked table in your browser
jobbot show 26        # details and the model's reasoning for job #26
jobbot draft 26       # cover letter, resume highlights, "why us", questions to ask (saved in applications\)
jobbot apply 26       # copies the cover letter, opens the application page, records whether you submitted
jobbot mark 26 interviewing      # new | shortlisted | applied | interviewing | offer | rejected | skipped
jobbot list --status applied
```

## How it works

1. **Fetch** every posting from the public job boards in `config.toml` (Greenhouse, Lever and Ashby APIs, plus Adzuna if you add a key). These are official listing APIs, so there is no scraping and no login.
2. **Filter** for free: the title must match your target roles and avoid senior titles, the job must be in DFW or open to remote US candidates, and posted pay must reach `min_salary`.
3. **Score** new jobs against your resume (fit 0 to 100, level fit, matched and missing skills, red flags, pay estimate) using schema-constrained JSON output validated with Pydantic. DFW jobs are scored first, and each job is only ever scored once.
4. **Apply**: you submit each application yourself. jobbot writes a tailored draft from facts in your resume only, copies the cover letter and opens the page. It never submits for you, because these sites prohibit automated submissions and every application should be reviewed before it goes out.

## Settings

Copy `config.example.toml` to `config.toml` and edit it: resume path, pay floor, cities, title keywords, which companies to watch, and the scoring budget per run.

The LLM is any OpenAI-compatible chat endpoint. Defaults: `LLM_BASE_URL=http://localhost:11434/v1` (Ollama) and `LLM_MODEL=qwen3:8b`. To use a hosted model instead, set `LLM_BASE_URL`, `LLM_MODEL` and `LLM_API_KEY` in `.env`, plus `LLM_PRICE_IN` / `LLM_PRICE_OUT` (USD per million tokens) if you want cost totals.

`.env` can also hold `ADZUNA_APP_ID` / `ADZUNA_APP_KEY`. Get a free key at https://developer.adzuna.com to add local DFW employers (banks, airlines, Toyota, healthcare) that don't use the public boards.

Your data stays on your machine in `config.toml`, `jobs.db`, `applications\` and `report.html` (all git-ignored).

## Tests

```
pytest
```
