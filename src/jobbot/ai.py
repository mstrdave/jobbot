"""LLM scoring of how well each job fits the resume, and drafting of application material.

Talks to any OpenAI-compatible chat completions endpoint. The default is a local Ollama server,
so scoring is free and nothing leaves the machine. Point LLM_BASE_URL / LLM_MODEL / LLM_API_KEY at a
hosted provider (free tiers included) to use a larger model instead. Rate limits (HTTP 429) and brief
server errors are retried with backoff, so free tiers with tight per-minute limits still finish a run.
"""

from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ValidationError
from pypdf import PdfReader

BASE_URL = os.environ.get("LLM_BASE_URL", "http://localhost:11434/v1").rstrip("/")
MODEL = os.environ.get("LLM_MODEL", "qwen3:8b")
API_KEY = os.environ.get("LLM_API_KEY", "")
PRICE_IN = float(os.environ.get("LLM_PRICE_IN", "0"))
PRICE_OUT = float(os.environ.get("LLM_PRICE_OUT", "0"))
TIMEOUT = float(os.environ.get("LLM_TIMEOUT", "300"))
MAX_DESCRIPTION_CHARS = int(os.environ.get("LLM_MAX_DESC_CHARS", "15000"))
WORKERS = int(os.environ.get("LLM_WORKERS", "2"))
MAX_RETRIES = int(os.environ.get("LLM_MAX_RETRIES", "6"))
RETRY_STATUSES = {429, 500, 502, 503, 504}


class FitAssessment(BaseModel):
    fit_score: int
    level_fit: Literal["good", "stretch", "too_senior", "too_junior"]
    matched_skills: list[str]
    missing_skills: list[str]
    salary_estimate: str
    why: str
    red_flags: list[str]


class ApplicationKit(BaseModel):
    cover_letter: str
    resume_highlights: list[str]
    why_this_company: str
    questions_to_ask: list[str]


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0


SCORING_RULES = """You screen job postings for one candidate. Be a realistic recruiter, not a cheerleader.

Score fit_score from 0 to 100:
- 85 to 100: candidate meets nearly all must-haves at the right level; a strong interview chance.
- 70 to 84: good fit with a gap or two that a cover letter can address.
- 50 to 69: stretch; several missing requirements or the level is a bit high.
- below 50: poor fit (wrong field, far too senior, or a hard requirement the candidate lacks such as a
  security clearance, a PhD, or years of experience well beyond theirs).
level_fit: compare required years and seniority with the candidate's.
salary_estimate: the posted range if given, otherwise your best estimate for this role and location in USD,
marked "est.".
why: two sentences at most. red_flags: hard blockers only (clearance, relocation outside Texas, degree, years).
Only list skills that actually appear in the resume as matched_skills."""

DRAFT_RULES = """You help one candidate apply to a job. Write in their voice: direct, specific, no clichés,
no exaggeration. Only use facts from the resume; never invent employers, numbers or skills.
cover_letter: 180 to 250 words, three short paragraphs, no placeholders, no address block, plain text.
resume_highlights: the 3 to 5 resume points to move to the top for this job, quoted or lightly reworded.
why_this_company: 2 to 3 sentences grounded in the posting.
questions_to_ask: 3 sharp questions for the interviewer."""


def resume_text(path: str) -> str:
    return "\n".join(p.extract_text() or "" for p in PdfReader(path).pages).strip()


def _post_chat(payload: dict) -> dict:
    # Some providers sit behind Cloudflare, which rejects the default Python-urllib user agent (error 1010).
    headers = {"Content-Type": "application/json", "User-Agent": "jobbot/0.1"}
    if API_KEY:
        headers["Authorization"] = f"Bearer {API_KEY}"
    body = json.dumps(payload).encode()
    for attempt in range(MAX_RETRIES + 1):
        req = urllib.request.Request(f"{BASE_URL}/chat/completions", data=body, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
                return json.loads(resp.read())
        except urllib.error.HTTPError as e:
            if e.code not in RETRY_STATUSES or attempt == MAX_RETRIES:
                detail = e.read().decode(errors="replace")[:300]
                raise RuntimeError(f"LLM endpoint returned HTTP {e.code}: {detail}") from e
            time.sleep(_retry_delay(e.headers.get("Retry-After"), attempt))
    raise AssertionError("unreachable")


def _retry_delay(retry_after: str | None, attempt: int) -> float:
    """Seconds to wait before retrying: the server's Retry-After if given, else exponential backoff."""
    try:
        return min(float(retry_after), 120.0)
    except (TypeError, ValueError):
        return min(2.0 * 2 ** attempt, 60.0)


def _extract_json(text: str) -> str:
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()
    start, end = text.find("{"), text.rfind("}")
    return text[start:end + 1] if start != -1 and end > start else text


class Assistant:
    def __init__(self, resume: str, target: str, post=_post_chat):
        self.post = post
        self.candidate = f"<resume>\n{resume}\n</resume>\n\n<what_they_want>\n{target}\n</what_they_want>"

    def _call(self, rules: str, prompt: str, schema: type[BaseModel], max_tokens: int):
        payload = {
            "model": MODEL,
            "max_tokens": max_tokens,
            "temperature": 0.2,
            "messages": [
                {"role": "system", "content": f"{rules}\n\n{self.candidate}\n\nReply with JSON only."},
                {"role": "user", "content": prompt},
            ],
            "response_format": {"type": "json_schema",
                                "json_schema": {"name": schema.__name__, "schema": schema.model_json_schema()}},
        }
        data = self.post(payload)
        content = data["choices"][0]["message"].get("content") or ""
        try:
            parsed = schema.model_validate_json(_extract_json(content))
        except ValidationError as e:
            raise RuntimeError(f"model returned invalid JSON: {e.errors()[0]['msg']}") from e
        u = data.get("usage") or {}
        return parsed, Usage(u.get("prompt_tokens", 0), u.get("completion_tokens", 0))

    @staticmethod
    def describe(job) -> str:
        desc = (job["description"] or "")[:MAX_DESCRIPTION_CHARS]
        pay = job["salary_text"] or "not posted"
        return (f"Company: {job['company']}\nTitle: {job['title']}\nLocation: {job['location']}\n"
                f"Posted pay: {pay}\nURL: {job['url']}\n\n<posting>\n{desc}\n</posting>")

    def score(self, job) -> tuple[FitAssessment, Usage]:
        out, usage = self._call(SCORING_RULES, "Assess this job for the candidate.\n\n" + self.describe(job),
                                FitAssessment, max_tokens=4000)
        out.fit_score = max(0, min(100, out.fit_score))
        return out, usage

    def score_many(self, jobs, workers: int = WORKERS, on_done=None) -> list[tuple]:
        def run(job):
            try:
                result = (job, *self.score(job), None)
            except Exception as e:  # noqa: BLE001 - keep scoring the rest
                result = (job, None, None, e)
            if on_done:
                on_done(result)
            return result

        with ThreadPoolExecutor(workers) as ex:
            return list(ex.map(run, jobs))

    def draft(self, job) -> ApplicationKit:
        out, _ = self._call(DRAFT_RULES, "Prepare my application for this job.\n\n" + self.describe(job),
                            ApplicationKit, max_tokens=8000)
        return out


def cost_usd(usage) -> float:
    """Cost from LLM_PRICE_IN / LLM_PRICE_OUT (USD per million tokens); zero for a local model."""
    if usage is None:
        return 0.0
    return (usage.input_tokens * PRICE_IN + usage.output_tokens * PRICE_OUT) / 1e6
