import tomllib
from pathlib import Path

from jobbot.filters import location_ok, parse_salary, prefilter, salary_ok, strip_html, title_ok
from jobbot.models import Job

SEARCH = tomllib.loads(Path(__file__).parents[1].joinpath("config.example.toml").read_text(encoding="utf-8"))["search"]


def job(title="Software Engineer", location="Dallas, TX", remote=False, smin=None, smax=None):
    return Job("k", "test", "Co", title, location, "u", remote=remote, salary_min=smin, salary_max=smax)


def test_titles():
    assert title_ok("Software Engineer, Backend", SEARCH)
    assert title_ok("Machine Learning Engineer", SEARCH)
    assert title_ok("Software Engineer, New Grad 2027", SEARCH)
    assert not title_ok("Senior Software Engineer", SEARCH)
    assert not title_ok("Staff Data Engineer", SEARCH)
    assert not title_ok("Engineering Manager", SEARCH)
    assert not title_ok("Account Executive", SEARCH)
    assert title_ok("Software Engineer, Drive Platform", SEARCH)  # 'iv' must not match inside words


def test_locations():
    assert location_ok(job(location="Plano, Texas"), SEARCH)
    assert location_ok(job(location="Remote - US"), SEARCH)
    assert location_ok(job(location="Remote", remote=True), SEARCH)
    assert location_ok(job(location="San Francisco, CA / Remote (United States)"), SEARCH)
    assert not location_ok(job(location="Austin, TX"), SEARCH)
    assert not location_ok(job(location="Remote - Canada"), SEARCH)
    assert not location_ok(job(location="London, UK"), SEARCH)
    assert not location_ok(job(location="New York, NY"), SEARCH)


def test_salary_parsing():
    assert parse_salary("The base pay range is $120,000 - $150,000 per year.") == (120000, 150000)
    assert parse_salary("Pay: $110K–$140K plus equity") == (110000, 140000)
    assert parse_salary("$45/hour") == (45 * 2080, 45 * 2080)
    assert parse_salary("We raised $50 million") == (None, None)
    assert parse_salary("") == (None, None)


def test_salary_floor():
    assert salary_ok(job(smin=100000, smax=130000), SEARCH)
    assert not salary_ok(job(smin=60000, smax=75000), SEARCH)
    assert salary_ok(job(), SEARCH)  # unknown pay kept by default


def test_prefilter_and_html():
    assert prefilter(job(), SEARCH)
    assert not prefilter(job(title="Senior Software Engineer"), SEARCH)
    assert strip_html("&lt;p&gt;Hello&lt;/p&gt;&lt;ul&gt;&lt;li&gt;A&lt;/li&gt;&lt;/ul&gt;") == "Hello\n A"
