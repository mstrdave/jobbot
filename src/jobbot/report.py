"""A static HTML page of ranked jobs, opened in the browser."""

from __future__ import annotations

import html
import json
from datetime import datetime


def _pay(r) -> str:
    if r["salary_text"]:
        return r["salary_text"]
    a = json.loads(r["assessment"] or "{}")
    return a.get("salary_estimate", "")


def render(rows) -> str:
    body = []
    for r in rows:
        a = json.loads(r["assessment"] or "{}")
        flags = "".join(f'<span class="flag">{html.escape(f)}</span>' for f in a.get("red_flags", []))
        body.append(f"""<tr class="s-{html.escape(r['status'])}">
<td class="num">{r['id']}</td>
<td class="score">{r['score']}</td>
<td><a href="{html.escape(r['url'])}" target="_blank" rel="noopener">{html.escape(r['title'])}</a>
<div class="sub">{html.escape(r['company'])} &middot; {html.escape(r['location'])}</div></td>
<td class="pay">{html.escape(_pay(r))}</td>
<td>{html.escape(a.get('why', ''))}{flags}
<div class="sub">Missing: {html.escape(', '.join(a.get('missing_skills', [])) or 'none')}</div></td>
<td>{html.escape(r['status'])}</td></tr>""")
    stamp = datetime.now().strftime("%b %d, %Y %I:%M %p")
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Job Matches</title>
<style>
:root {{ --bg:#f7f6f2; --card:#fff; --text:#1c1c1a; --muted:#6c6b66; --line:#e2dfd6;
  --accent:#1f5fbf; --flag:#b3261e; }}
@media (prefers-color-scheme: dark) {{ :root {{ --bg:#151514; --card:#1f1f1e; --text:#ecebe6; --muted:#a3a29c;
  --line:#353430; --accent:#7fb0ff; --flag:#ff8a80; }} }}
body {{ margin:0; background:var(--bg); color:var(--text); font:15px/1.45 system-ui, "Segoe UI", sans-serif; }}
main {{ max-width:1200px; margin:0 auto; padding:20px 16px; }}
h1 {{ font-size:1.3rem; margin:0 0 4px; }} .meta {{ color:var(--muted); margin-bottom:16px; font-size:.9rem; }}
.wrap {{ overflow-x:auto; }}
table {{ width:100%; border-collapse:collapse; background:var(--card); border-radius:10px; overflow:hidden; }}
th, td {{ padding:9px 10px; border-bottom:1px solid var(--line); text-align:left; vertical-align:top; }}
th {{ font-size:.75rem; text-transform:uppercase; color:var(--muted); }}
a {{ color:var(--accent); font-weight:600; text-decoration:none; }} a:hover {{ text-decoration:underline; }}
.sub {{ color:var(--muted); font-size:.82rem; margin-top:2px; }}
.score {{ font-weight:700; font-size:1.05rem; font-variant-numeric:tabular-nums; }}
.num, .pay {{ white-space:nowrap; font-variant-numeric:tabular-nums; }}
.flag {{ display:inline-block; margin:4px 4px 0 0; font-size:.75rem; color:var(--flag); border:1px solid var(--flag);
  border-radius:4px; padding:0 5px; }}
tr.s-applied td, tr.s-interviewing td {{ opacity:.6; }}
</style></head><body><main>
<h1>Job matches</h1>
<div class="meta">{len(rows)} jobs, best fit first. Updated {stamp}. Use the # with <code>jobbot draft #</code> and
<code>jobbot apply #</code>.</div>
<div class="wrap"><table><thead>
<tr><th>#</th><th>Fit</th><th>Role</th><th>Pay</th><th>Why</th><th>Status</th></tr></thead>
<tbody>{''.join(body)}</tbody></table></div></main></body></html>"""
