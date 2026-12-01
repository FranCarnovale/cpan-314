"""
Tests for the parser, scraper helpers, analytics and report.

Run from the project root:

    python -m unittest discover tests -v

No network access is needed: pages are built from small HTML snippets.
"""
import csv
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from bs4 import BeautifulSoup

from analytics.analytics_engine import AnalyticsEngine
from jobScraper.job_parser import JobParser, canonicalize_certifications
from jobScraper.job_scraper import JobScraper, looks_like_job_posting
from managers.csv_manager import CSVManager
from models import Company, Job
from seedCompanies.importCompanies import create_companies
from utils.data_validator import DataValidator
from utils.logger import Logger


def make_company(company_id="acme", segment="Commercial", needs_review=False) -> Company:
    return Company(company_id, "Acme Drones", "https://acme.example", "Drone Manufacturing", "Sub", "Cat",
                   "Toronto, ON, Canada", "2026-01-01", "2026-01-01", segment, needs_review)


def make_job(**overrides) -> Job:
    fields = dict(
        job_id="acme_1", company_id="acme", company_name="Acme Drones", company_website="https://acme.example",
        job_url="https://acme.example/jobs/1", title="Pilot", skills_required="Python, ROS",
        certifications_required="FAA Part 107", experience_level="Senior", salary_min=90000.0,
        salary_max=110000.0, location="Toronto", employment_type="Full-time", post_date="",
        scraped_date=date.today().isoformat(),
    )
    fields.update(overrides)
    return Job(**fields)


def soup_of(html: str) -> BeautifulSoup:
    return BeautifulSoup(html, "html.parser")


class CertificationTests(unittest.TestCase):
    def test_transport_canada_levels_give_one_label(self):
        self.assertEqual(canonicalize_certifications("Transport Canada Basic RPAS certificate required"),
                         ["Transport Canada Basic RPAS"])
        self.assertEqual(canonicalize_certifications("RPAS Pilot Certificate - Advanced Operations"),
                         ["Transport Canada Advanced RPAS"])
        self.assertEqual(canonicalize_certifications("advanced rpas and TRANSPORT CANADA rules"),
                         ["Transport Canada Advanced RPAS"])

    def test_casing_does_not_split_counts(self):
        self.assertEqual(canonicalize_certifications("transport canada"), canonicalize_certifications("Transport Canada"))

    def test_bare_rpas_is_not_a_certification(self):
        self.assertEqual(canonicalize_certifications("Experience operating RPAS in the field"), [])

    def test_faa_labels(self):
        self.assertEqual(canonicalize_certifications("FAA Part 107 licence"), ["FAA Part 107"])
        self.assertEqual(canonicalize_certifications("Part 107, FAA"), ["FAA Part 107"])
        self.assertEqual(canonicalize_certifications("work with the FAA on waivers"), ["FAA (unspecified)"])

    def test_other_certifications(self):
        self.assertEqual(canonicalize_certifications("Professional Engineer (P.Eng.) with PMP and ISO 9001"),
                         ["P.Eng.", "PMP", "ISO 9001"])
        self.assertEqual(canonicalize_certifications(""), [])
        self.assertEqual(canonicalize_certifications(None), [])

    def test_relabelling_is_stable(self):
        for text in ["Transport Canada Advanced RPAS", "FAA (unspecified)", "FAA Part 107, PMP", "P.Eng."]:
            once = ", ".join(canonicalize_certifications(text))
            self.assertEqual(once, text)


class ParserTests(unittest.TestCase):
    def setUp(self):
        self.parser = JobParser()

    def test_skills_with_symbols(self):
        skills = self.parser._extract_skills("We use C++, C#, Node.js and Python daily.")
        for skill in ("C++", "C#", "Node.js", "Python"):
            self.assertIn(skill, skills)

    def test_java_is_not_javascript(self):
        self.assertEqual(self.parser._extract_skills("JavaScript only"), ["JavaScript"])

    def test_go_needs_technology_context(self):
        self.assertNotIn("Go", self.parser._extract_skills("Help us go to market. Go beyond the expected."))
        self.assertIn("Go", self.parser._extract_skills("Languages: Python, Go, Rust"))
        self.assertIn("Go", self.parser._extract_skills("Experience with Golang"))

    def test_salary_range(self):
        text = "The annual base salary range for this position is $170,000 - $277,500*."
        self.assertEqual(self.parser._extract_salary(text), (170000.0, 277500.0))
        self.assertEqual(self.parser._extract_salary("Salary: $80k to $100k per year"), (80000.0, 100000.0))
        self.assertEqual(self.parser._extract_salary("Compensation: $95,000 annually"), (95000.0, 95000.0))

    def test_salary_is_never_guessed(self):
        for text in [
            "We raised $230M in funding last year.",
            "Mental health benefit of $2,750 per year.",
            "Pay: $47 per hour for this internship.",
            "Win a $500 gift card.",
            "No salary mentioned at all.",
        ]:
            self.assertEqual(self.parser._extract_salary(text), (0.0, 0.0), text)

    def test_experience_prefers_title(self):
        body = "You will lead projects and mentor our internship students. Reports to senior staff."
        self.assertEqual(self.parser._extract_experience_level(body, "Senior Flight Engineer"), "Senior")
        self.assertEqual(self.parser._extract_experience_level(body, "Flight Engineer"), "")
        self.assertEqual(self.parser._extract_experience_level("This is a 4-month internship.", "Flight Engineer"), "Intern")

    def test_remote_ignores_drone_vocabulary(self):
        self.assertEqual(self.parser._extract_location("Licensed remote pilot for remote sensing flights."), "")
        self.assertEqual(self.parser._extract_location("This is a remote position."), "Remote")
        self.assertEqual(self.parser._extract_location("Hybrid VTOL aircraft design in Toronto"), "Toronto")

    def test_parse_uses_page_location_and_date(self):
        scraped = {"job_url": "https://acme.example/jobs/9", "title": "Senior Pilot",
                   "job_text": "Fully remote. Transport Canada Advanced RPAS required.",
                   "post_date": "2026-10-01", "location": "Calgary, Alberta, Canada"}
        job = self.parser.parse(scraped, make_company())
        self.assertEqual(job.location, "Calgary, Alberta, Canada")
        self.assertEqual(job.post_date, "2026-10-01")
        self.assertEqual(job.certifications_required, "Transport Canada Advanced RPAS")
        self.assertEqual((job.salary_min, job.salary_max), (0.0, 0.0))
        self.assertTrue(job.validate_data())


class ScraperHelperTests(unittest.TestCase):
    def setUp(self):
        self.scraper = JobScraper.__new__(JobScraper)  # helpers need no network session

    def test_job_schema_gives_date_and_location(self):
        soup = soup_of('''<script type="application/ld+json">{"@graph": [{"@type": "WebPage"},
            {"@type": "JobPosting", "datePosted": "2026-10-20T09:00:00Z",
             "jobLocation": {"address": {"addressLocality": "Ottawa", "addressRegion": "ON", "addressCountry": "CA"}}}]}
            </script>''')
        schema = self.scraper._find_job_posting_schema(soup)
        self.assertEqual(self.scraper._extract_post_date(soup, schema), "2026-10-20")
        self.assertEqual(self.scraper._extract_location(soup, schema), "Ottawa, ON, CA")

    def test_non_job_schema_is_ignored(self):
        soup = soup_of('<script type="application/ld+json">{"@type": "BreadcrumbList"}</script><p>Hello</p>')
        self.assertEqual(self.scraper._find_job_posting_schema(soup), {})
        self.assertEqual(self.scraper._extract_post_date(soup, {}), "")

    def test_broken_schema_does_not_crash(self):
        soup = soup_of('<script type="application/ld+json">{not json</script>')
        self.assertEqual(self.scraper._find_job_posting_schema(soup), {})

    def test_posted_text_and_future_dates(self):
        self.assertEqual(self.scraper._extract_post_date(soup_of("<p>Posted on March 5, 2026</p>")), "2026-03-05")
        self.assertEqual(self.scraper._extract_post_date(soup_of("<p>Date posted: 2026-02-11</p>")), "2026-02-11")
        future = (date.today() + timedelta(days=30)).isoformat()
        self.assertEqual(self.scraper._extract_post_date(soup_of(f'<time datetime="{future}">soon</time>')), "")

    def test_location_line(self):
        soup = soup_of("<h1>Autonomy Engineer</h1><div>San Mateo, California, United States- Full-time</div>")
        self.assertEqual(self.scraper._extract_location(soup), "San Mateo, California, United States")
        self.assertEqual(self.scraper._extract_location(soup_of("<p>Montreal, QC</p>")), "Montreal, QC")
        self.assertEqual(self.scraper._extract_location(soup_of("<p>Fast, Reliable, Friendly</p>")), "")

    def test_extract_job_text_reads_schema_before_text(self):
        html = '''<html><body><main><h1>Drone Pilot</h1>
            <script type="application/ld+json">{"@type": "JobPosting", "datePosted": "2026-09-09"}</script>
            <p>Fly drones.</p></main></body></html>'''

        class FakeResponse:
            text = html

        scraper = JobScraper()
        scraper._request_page = lambda url: FakeResponse()
        scraped = scraper.extract_job_text("https://acme.example/jobs/1")
        self.assertEqual(scraped["post_date"], "2026-09-09")
        self.assertTrue(scraped["has_job_schema"])
        self.assertEqual(scraped["title"], "Drone Pilot")

    def test_dedupe_ignores_fragments(self):
        urls = ["https://a.example/jobs/1", "https://a.example/jobs/1#apply", "https://a.example/jobs/2"]
        self.assertEqual(self.scraper._deduplicate_urls(urls), ["https://a.example/jobs/1", "https://a.example/jobs/2"])

    def test_job_posting_gate(self):
        careers = "https://www.skydio.com/careers"
        self.assertTrue(looks_like_job_posting("https://www.skydio.com/jobs/abc-123/?gh_jid=abc-123", "Engineer", careers))
        self.assertTrue(looks_like_job_posting("https://www.ara-uas.com/career/lead-engineer", "Lead engineer"))
        self.assertTrue(looks_like_job_posting("https://x.example/about/team", "Pilot", has_job_schema=True))
        self.assertFalse(looks_like_job_posting("https://www.skydio.com/careers#job-listing", "Fly", careers))
        self.assertFalse(looks_like_job_posting("https://draganfly.com/careers/", "Careers - Draganfly"))
        self.assertFalse(looks_like_job_posting("https://www.bchydro.com/work-with-us/Careers/employee-benefits.html",
                                                "Employee benefits"))
        self.assertFalse(looks_like_job_posting("https://www.hydroone.com/careers/diversity", "Diversity"))


class CompanyAndCsvTests(unittest.TestCase):
    def test_segment_defaults_to_other_and_review(self):
        company = Company("x", "X", "https://x.example", "", "", "", "", "", "")
        self.assertEqual((company.drone_segment, company.needs_review), ("Other", True))
        self.assertEqual(make_company(segment="Nonsense").drone_segment, "Other")
        self.assertFalse(make_company(needs_review="False").needs_review)

    def test_seed_companies_all_have_a_valid_segment(self):
        companies = create_companies()
        self.assertEqual(len(companies), 21)
        for company in companies:
            self.assertIn(company.drone_segment, Company.SEGMENTS)
        self.assertTrue(any(company.needs_review for company in companies))

    def test_csv_round_trip(self):
        with tempfile.TemporaryDirectory() as folder:
            manager = CSVManager(str(Path(folder) / "companies.csv"), str(Path(folder) / "jobs.csv"))
            manager.write_companies([make_company(segment="Dual use", needs_review=True)])
            manager.append_job(make_job())
            with self.assertRaises(ValueError):
                manager.append_job(make_job())  # duplicate id

            company = manager.read_companies()[0]
            self.assertEqual((company.drone_segment, company.needs_review), ("Dual use", True))
            job = manager.read_jobs()[0]
            self.assertIsInstance(job.salary_min, float)
            self.assertEqual(job.salary_max, 110000.0)

    def test_old_companies_file_without_segment_columns_still_loads(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "companies.csv"
            with path.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.writer(handle)
                writer.writerow(["company_id", "name", "website", "industry_highlevel", "industry_subcategory",
                                 "category", "location", "date_added", "last_validated"])
                writer.writerow(["x", "X", "https://x.example", "a", "b", "c", "d", "2026-01-01", "2026-01-01"])
            company = CSVManager(str(path), str(Path(folder) / "jobs.csv")).read_companies()[0]
            self.assertEqual((company.drone_segment, company.needs_review), ("Other", True))

    def test_validator_accepts_a_complete_job(self):
        with tempfile.TemporaryDirectory() as folder:
            validator = DataValidator(logger=Logger(log_file_path=str(Path(folder) / "app.log"), log_level="ERROR"))
            self.assertTrue(validator.validate_job(make_job()))
            self.assertFalse(validator.validate_job(make_job(job_url="")))


class AnalyticsAndReportTests(unittest.TestCase):
    def setUp(self):
        today = date.today()
        self.jobs = [
            make_job(job_id="1", post_date=(today - timedelta(days=10)).isoformat()),
            make_job(job_id="2", company_id="other_co", certifications_required="",
                     salary_min=0.0, salary_max=0.0, location=""),
            make_job(job_id="3", company_id="unknown", salary_min=47.0, salary_max=47.0,
                     scraped_date=(today - timedelta(days=100)).isoformat()),
        ]
        self.companies = {
            "acme": make_company("acme", "Defense"),
            "other_co": make_company("other_co", "Other", needs_review=True),
        }
        self.report = AnalyticsEngine(self.jobs, self.companies).generate_report()

    def test_segments_always_list_all_four(self):
        self.assertEqual(self.report.segment_breakdown,
                         {"Commercial": 0, "Defense": 1, "Dual use": 0, "Other": 2})

    def test_salary_ignores_blank_and_implausible_values(self):
        self.assertEqual(self.report.salary_analysis["jobs_with_salary"], 1)
        self.assertEqual(self.report.salary_analysis["average_min_salary"], 90000)
        self.assertEqual(self.report.salary_analysis["jobs_total"], 3)

    def test_freshness(self):
        freshness = self.report.posting_freshness
        self.assertEqual(freshness["Jobs with an employer posted date"], 1)
        self.assertEqual(freshness["Jobs without an employer posted date"], 2)
        self.assertEqual(freshness["Average days since employer posted"], 10)
        self.assertEqual(freshness["First seen (by our scraper) in last 30 days"], 2)

    def test_review_flags(self):
        self.assertIn("Acme Drones", self.report.review_flags)  # other_co shares the display name
        self.assertIn("unknown", self.report.review_flags)

    def test_counts(self):
        self.assertEqual(self.report.top_certifications, {"FAA Part 107": 2})
        self.assertEqual(self.report.regional_breakdown, {"Toronto": 2, "Unknown": 1})

    def test_empty_dataset_does_not_crash(self):
        report = AnalyticsEngine([], {}).generate_report()
        self.assertEqual(report.salary_analysis["average_min_salary"], "n/a")
        self.assertIn("# Job Market Report", report.to_markdown())

    def test_report_outputs(self):
        markdown = self.report.to_markdown()
        html = self.report.to_html()
        for heading in ("Top Skills", "Top Certifications", "Drone Segment Breakdown", "Regional Breakdown",
                        "Posting Freshness", "Companies Flagged for Review"):
            self.assertIn(f"## {heading}", markdown)
            self.assertIn(f"<h2>{heading}</h2>", html)
        self.assertNotIn("{", html)  # no unfilled placeholders
        with tempfile.TemporaryDirectory() as folder:
            charts = self.report.export_visualizations(folder)
            self.assertTrue(charts)
            for chart in charts:
                self.assertTrue(chart.exists() and chart.stat().st_size > 0)

    def test_html_escapes_text(self):
        self.report.top_skills = {"<script>x</script>": 1}
        self.assertNotIn("<script>x", self.report.to_html())


class ReviewFlagTests(unittest.TestCase):
    def test_unnamed_certifications_are_marked_unspecified(self):
        self.assertEqual(canonicalize_certifications("Must hold a valid drone pilot licence"),
                         ["Drone pilot licence (unspecified)"])
        self.assertEqual(canonicalize_certifications("Transport Canada certification is an asset"),
                         ["Transport Canada RPAS (unspecified)"])
        # A named licence wins over the generic wording.
        self.assertEqual(canonicalize_certifications("Drone pilot licence (FAA Part 107) required"),
                         ["FAA Part 107"])

    def test_parser_flags_jobs_with_unspecified_certifications(self):
        parser = JobParser()
        flagged = parser.parse({"job_url": "https://acme.example/jobs/9", "title": "Pilot",
                                "job_text": "A drone pilot certificate is required."}, make_company())
        self.assertTrue(flagged.needs_review)
        self.assertIn("Drone pilot licence (unspecified)", flagged.review_reason)

        clean = parser.parse({"job_url": "https://acme.example/jobs/10", "title": "Pilot",
                              "job_text": "Transport Canada Advanced RPAS certificate required."}, make_company())
        self.assertFalse(clean.needs_review)
        self.assertEqual(clean.review_reason, "")

    def test_review_columns_round_trip_and_old_jobs_file_is_upgraded(self):
        with tempfile.TemporaryDirectory() as folder:
            jobs_path = Path(folder) / "jobs.csv"
            old_headers = list(make_job().to_csv_row())[:-2]  # file from before the review columns
            with jobs_path.open("w", newline="", encoding="utf-8") as handle:
                writer = csv.DictWriter(handle, fieldnames=old_headers)
                writer.writeheader()
                writer.writerow({k: v for k, v in make_job(job_id="old").to_csv_row().items() if k in old_headers})

            manager = CSVManager(str(Path(folder) / "companies.csv"), str(jobs_path))
            flagged = make_job(job_id="new")
            flagged.set_review(["certification not named exactly", "certification not named exactly"])
            manager.append_job(flagged)

            jobs = {job.job_id: job for job in manager.read_jobs()}
            self.assertFalse(jobs["old"].needs_review)
            self.assertTrue(jobs["new"].needs_review)
            self.assertEqual(jobs["new"].review_reason, "certification not named exactly")
            self.assertTrue(manager.has_job("new"))

    def test_report_lists_flagged_jobs_and_labels_first_seen(self):
        job = make_job()
        job.set_review(["certification not named exactly: FAA (unspecified)"])
        report = AnalyticsEngine([job], {"acme": make_company()}).generate_report()
        self.assertEqual(len(report.job_review_flags), 1)
        markdown = report.to_markdown()
        self.assertIn("## Jobs Flagged for Review", markdown)
        self.assertIn("not the date the employer posted it", markdown)
        review_list = report.review_list_markdown()
        self.assertIn("[Pilot](https://acme.example/jobs/1)", review_list)
        self.assertIn("## Companies (0)", review_list)


class JobBoardTests(unittest.TestCase):
    class FakeResponse:
        def __init__(self, url, payload=None, text=""):
            self.url, self._payload, self.text, self.status_code = url, payload, text, 200

        def json(self):
            return self._payload

    def setUp(self):
        self.scraper = JobScraper(min_delay=0, max_delay=0)
        self.scraper.logger.setLevel("ERROR")
        self.requested = []

    def serve(self, pages: dict):
        def fake_request(url):
            self.requested.append(url)
            for prefix, (payload, text) in pages.items():
                if url.startswith(prefix):
                    return self.FakeResponse(url, payload, text)
            raise AssertionError(f"unexpected request {url}")
        self.scraper._request_page = fake_request

    def test_rippling_board(self):
        self.serve({
            "https://example.ca/careers": (None, '<script src="https://static-assets.ripplingcdn.com/ats/embeds/'
                                                 'job-board.v1.js" data-job-board-id="acme-inc"></script>'),
            "https://api.rippling.com/platform/api/ats/v1/board/acme-inc/jobs": ([
                {"name": "Pilot", "url": "https://ats.rippling.com/acme-inc/jobs/1",
                 "workLocation": {"label": "Toronto, Canada"}},
                {"name": "Pilot", "url": "https://ats.rippling.com/acme-inc/jobs/1",
                 "workLocation": {"label": "Ottawa, Canada"}},
            ], ""),
            "https://ats.rippling.com/acme-inc/jobs/1": (None, "<html><body><main>Fly drones.</main></body></html>"),
        })
        self.assertEqual(self.scraper.extract_job_links("https://example.ca/careers"),
                         ["https://ats.rippling.com/acme-inc/jobs/1"])
        scraped = self.scraper.extract_job_text("https://ats.rippling.com/acme-inc/jobs/1")
        self.assertEqual(scraped["title"], "Pilot")
        self.assertEqual(scraped["location"], "Toronto, Canada / Ottawa, Canada")
        self.assertTrue(scraped["has_job_schema"])

    def test_bamboohr_board(self):
        self.serve({
            "https://example.ca/careers": (None, '<a href="https://acme.bamboohr.com/careers">Jobs</a>'),
            "https://acme.bamboohr.com/careers/list": ({"result": [{"id": "7"}, {"id": "7"}]}, ""),
            "https://acme.bamboohr.com/careers/7/detail": ({"result": {"jobOpening": {
                "jobOpeningName": "RPAS Pilot", "employmentStatusLabel": "Full-Time",
                "location": {"city": "Vaughan", "state": "Ontario", "addressCountry": "Canada"},
                "description": "<p>Transport Canada <b>Advanced RPAS</b> certificate required.</p>",
                "datePosted": "2026-01-05"}}}, ""),
        })
        self.assertEqual(self.scraper.extract_job_links("https://example.ca/careers"),
                         ["https://acme.bamboohr.com/careers/7"])
        scraped = self.scraper.extract_job_text("https://acme.bamboohr.com/careers/7")
        self.assertEqual((scraped["title"], scraped["location"], scraped["post_date"]),
                         ("RPAS Pilot", "Vaughan, Ontario, Canada", "2026-01-05"))
        self.assertIn("Advanced RPAS", scraped["job_text"])
        job = JobParser().parse(scraped, make_company())
        self.assertEqual((job.certifications_required, job.employment_type),
                         ("Transport Canada Advanced RPAS", "Full-time"))

    def test_successfactors_is_searched_by_keyword(self):
        self.serve({
            "https://www.utility.example/careers": (None, '<a href="https://jobs.utility.example/go/Tech-Jobs/827000/">'
                                                          'Technical</a>'),
            "https://jobs.utility.example/search/?q=drone": (None, '<a href="/job/Toronto-Drone-Pilot/1/">x</a>'),
            "https://jobs.utility.example/search/?q=RPAS": (None, '<a href="/job/Toronto-Drone-Pilot/1/">x</a>'),
        })
        links = self.scraper.extract_job_links("https://www.utility.example/careers", keywords=["drone", "RPAS"])
        self.assertEqual(links, ["https://jobs.utility.example/job/Toronto-Drone-Pilot/1/"])

    def test_drone_filter_for_utilities(self):
        from jobScraper.job_parser import is_drone_related
        self.assertTrue(is_drone_related("Senior RPAS Operator"))
        self.assertTrue(is_drone_related("Line Technician", "operate UAVs for line inspection"))
        self.assertFalse(is_drone_related("Security Analyst", "protect the grid from dronesque threats"))


class ClaudeClientTests(unittest.TestCase):
    class FakeMessages:
        def __init__(self, answer, stop_reason="end_turn"):
            self.answer, self.stop_reason, self.calls = answer, stop_reason, []

        def create(self, **kwargs):
            from types import SimpleNamespace
            self.calls.append(kwargs)
            return SimpleNamespace(
                stop_reason=self.stop_reason,
                content=[SimpleNamespace(type="thinking", thinking=""), SimpleNamespace(type="text", text=self.answer)],
                usage=SimpleNamespace(input_tokens=2000, output_tokens=500),
            )

    def make_client(self, folder, answer, budget=50.0, stop_reason="end_turn"):
        from types import SimpleNamespace
        from clients.claude_api_client import ClaudeAPIClient
        messages = self.FakeMessages(answer, stop_reason)
        fake = SimpleNamespace(beta=SimpleNamespace(messages=messages))
        client = ClaudeAPIClient(monthly_budget=budget, usage_file=str(Path(folder) / "usage.json"), client=fake)
        return client, messages

    def answer(self, **overrides):
        import json
        data = {"certifications": ["FAA certification (unspecified)"], "skills": ["Python", "LiDAR"],
                "experience_level": "Senior", "salary_min": 0, "salary_max": 0, "is_drone_related": True,
                "uncertain": False, "uncertain_reason": ""}
        data.update(overrides)
        return json.dumps(data)

    def test_extract_tracks_cost_and_never_keeps_a_guessed_salary(self):
        with tempfile.TemporaryDirectory() as folder:
            client, messages = self.make_client(folder, self.answer(salary_min=45, salary_max=45))
            data = client.extract_job_data("text", title="Pilot", company_name="Acme")
            self.assertEqual((data["salary_min"], data["salary_max"]), (0.0, 0.0))
            request = messages.calls[0]
            self.assertEqual(request["model"], "claude-opus-5-5")
            self.assertEqual(request["output_config"]["format"]["type"], "json_schema")
            cost = client.get_cost_report()
            self.assertEqual(cost["month_calls"], 1)
            self.assertAlmostEqual(cost["month_cost_usd"], 0.018)  # 2000 * $4/M + 500 * $20/M

    def test_budget_cap_stops_calls(self):
        from clients.claude_api_client import BudgetExceededError
        with tempfile.TemporaryDirectory() as folder:
            client, messages = self.make_client(folder, self.answer(), budget=0.10)
            with self.assertRaises(BudgetExceededError):
                client.extract_job_data("text")
            self.assertEqual(messages.calls, [])

    def test_refusal_and_cut_off_answers_are_errors(self):
        with tempfile.TemporaryDirectory() as folder:
            for stop_reason in ("refusal", "max_tokens"):
                client, _ = self.make_client(folder, self.answer(), stop_reason=stop_reason)
                with self.assertRaises(ValueError):
                    client.extract_job_data("text")

    def test_company_marked_other_always_needs_review(self):
        import json
        with tempfile.TemporaryDirectory() as folder:
            client, _ = self.make_client(folder, json.dumps({"drone_segment": "Other", "is_drone_industry": False,
                                                             "needs_review": False, "reason": "subsea"}))
            self.assertTrue(client.validate_company({"name": "Kraken Robotics"})["needs_review"])

    def test_merge_follows_claude_certifications_and_flags_differences(self):
        import json
        from jobScraper.run_job_scraper import merge_claude_result
        job = make_job(certifications_required="FAA Part 107", skills_required="Python", experience_level="",
                       salary_min=0.0, salary_max=0.0)
        merge_claude_result(job, json.loads(self.answer(certifications=["Part 107 remote pilot certificate"],
                                                        salary_min=90000, salary_max=120000)))
        self.assertEqual(job.certifications_required, "FAA Part 107")
        self.assertEqual(job.skills_required, "Python, LiDAR")
        self.assertEqual((job.experience_level, job.salary_min), ("Senior", 90000))
        self.assertFalse(job.needs_review)

        merge_claude_result(job, json.loads(self.answer(uncertain=True, uncertain_reason="licence type unclear")))
        self.assertEqual(job.certifications_required, "FAA certification (unspecified)")
        self.assertTrue(job.needs_review)
        self.assertIn("certifications differ", job.review_reason)
        self.assertIn("licence type unclear", job.review_reason)


class RemovedPostingTests(unittest.TestCase):
    def manager(self, folder):
        manager = CSVManager(str(Path(folder) / "companies.csv"), str(Path(folder) / "jobs.csv"))
        manager.write_companies([make_company()])
        return manager

    def test_postings_are_removed_after_two_missing_runs_and_come_back_when_listed(self):
        from jobScraper.run_job_scraper import CompanyResult, mark_removed_jobs
        with tempfile.TemporaryDirectory() as folder:
            manager = self.manager(folder)
            status = Path(folder) / "job_status.json"
            manager.append_job(make_job(job_id="a", job_url="https://acme.example/jobs/1"))
            manager.append_job(make_job(job_id="b", job_url="https://acme.example/jobs/2"))

            def run(links, today):
                result = CompanyResult("acme", "Acme Drones", job_links=links)
                return mark_removed_jobs(manager, [result], today=today, status_file=status)

            def removed_dates():
                return {j.job_id: j.removed_date for j in manager.read_jobs()}

            self.assertEqual(run(["https://acme.example/jobs/1"], "2026-11-30"), [])  # missing once
            self.assertEqual(removed_dates(), {"a": "", "b": ""})
            removed = run(["https://acme.example/jobs/1"], "2026-12-07")             # missing twice
            self.assertEqual([job.job_id for job in removed], ["b"])
            self.assertEqual(removed_dates(), {"a": "", "b": "2026-12-07"})

            run(["https://acme.example/jobs/2"], "2026-12-14")  # b is back, a missing once
            self.assertEqual(removed_dates(), {"a": "", "b": ""})
            run(["https://acme.example/jobs/1", "https://acme.example/jobs/2"], "2026-12-21")
            run(["https://acme.example/jobs/2"], "2026-12-28")  # a's count was reset, so only once again
            self.assertEqual(removed_dates(), {"a": "", "b": ""})

    def test_a_site_that_failed_never_removes_postings(self):
        from jobScraper.run_job_scraper import CompanyResult, mark_removed_jobs
        with tempfile.TemporaryDirectory() as folder:
            manager = self.manager(folder)
            manager.append_job(make_job())
            failed = CompanyResult("acme", "Acme Drones", ok=False, error="site down")
            status = Path(folder) / "job_status.json"
            for _ in range(3):
                self.assertEqual(mark_removed_jobs(manager, [failed], status_file=status), [])
            self.assertTrue(manager.read_jobs()[0].is_active)

    def test_scrape_carries_on_after_a_company_fails(self):
        from unittest import mock
        from jobScraper import run_job_scraper
        with tempfile.TemporaryDirectory() as folder:
            manager = self.manager(folder)
            manager.write_companies([make_company("acme"), make_company("beta"), make_company("gamma")])
            manager.append_job(make_job(company_id="beta", job_id="beta_1"))
            scraper = mock.Mock()
            scraper.find_careers_url.side_effect = [RuntimeError("boom"), "https://beta.example/careers",
                                                    "https://gamma.example/careers"]
            # beta lists nothing but has saved jobs; gamma's page cannot be read
            scraper.extract_job_links.side_effect = [[], ConnectionError("timed out")]
            with mock.patch.object(run_job_scraper, "JobScraper", return_value=scraper):
                results = run_job_scraper.scrape(manager)
            self.assertEqual([(r.company_id, r.ok) for r in results],
                             [("acme", False), ("beta", False), ("gamma", False)])
            self.assertIn("boom", results[0].error)
            self.assertIn("saved postings kept", results[1].error)
            self.assertIn("could not read the careers page: timed out", results[2].error)

    def test_report_leaves_out_removed_postings_and_counts_them(self):
        jobs = [make_job(job_id="a"), make_job(job_id="b", removed_date="2026-11-01")]
        report = AnalyticsEngine(jobs, {"acme": make_company()}).generate_report()
        self.assertEqual(report.salary_analysis["jobs_total"], 1)
        self.assertEqual(report.posting_freshness["Postings taken down by the employer (not counted above)"], 1)
        self.assertEqual(len(report.newest_postings), 1)

    def test_job_board_page_lists_newest_postings_escaped(self):
        jobs = [make_job(job_id="a", title="Old <b>", scraped_date="2026-01-01"),
                make_job(job_id="b", title="New", post_date="2026-11-20")]
        report = AnalyticsEngine(jobs, {"acme": make_company()}).generate_report()
        self.assertEqual([p["title"] for p in report.newest_postings], ["New", "Old <b>"])
        self.assertEqual(report.newest_postings[0]["date_label"], "Posted")
        page = report.to_job_board_html()
        self.assertIn("Old &lt;b&gt;", page)
        self.assertIn('src="visualizations/top_skills.png"', page)
        self.assertIn("Companies hiring", page)


class SegmentDecisionTests(unittest.TestCase):
    def test_stakeholder_confirmed_volatus_and_kraken(self):
        companies = {company.company_id: company for company in create_companies()}
        self.assertEqual((companies["volatus_aerospace"].drone_segment,
                          companies["volatus_aerospace"].needs_review), ("Dual use", False))
        self.assertEqual((companies["kraken_robotics"].drone_segment,
                          companies["kraken_robotics"].needs_review), ("Other", False))


class ClaudeSampleTests(unittest.TestCase):
    def test_sample_mixes_pilot_maintenance_and_engineering(self):
        from clients.claude_sample_review import pick_sample, role_group
        titles = ["RPAS Pilot", "Flight Operator", "AME Technician", "Maintenance Lead",
                  "Software Engineer", "Ingénieur logiciel", "Sales Manager", "Marketing Lead"]
        jobs = [make_job(job_id=f"j{i}", title=title) for i, title in enumerate(titles)]
        jobs.append(make_job(job_id="gone", title="Pilot", removed_date="2026-01-01"))
        sample = pick_sample(jobs, size=7)
        groups = [role_group(job.title) for job in sample]
        self.assertEqual(groups[:3], ["Drone pilot", "Maintenance", "Engineering"])
        self.assertEqual(groups.count("Other"), 1)  # only fills what the three groups cannot
        self.assertNotIn("gone", [job.job_id for job in sample])

    def test_run_sample_does_not_change_the_saved_jobs(self):
        from clients.claude_sample_review import run_sample
        jobs = [make_job(job_id="j1", title="RPAS Pilot", certifications_required="")]

        def check(job, text):
            job.certifications_required = "Transport Canada Advanced RPAS"
            return True

        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / "sample.csv"
            self.assertEqual(run_sample(jobs, lambda job: "text", check, output=output), 1)
            row = next(csv.DictReader(output.open(encoding="utf-8")))
        self.assertEqual(row["claude_certifications"], "Transport Canada Advanced RPAS")
        self.assertEqual(row["reviewer_correct"], "")
        self.assertEqual(jobs[0].certifications_required, "")

    def test_postings_claude_did_not_check_are_not_written(self):
        from unittest import mock
        from clients.claude_sample_review import run_sample
        from jobScraper.run_job_scraper import ClaudeCheck
        client = mock.Mock()
        client.extract_job_data.side_effect = ImportError("No module named 'anthropic'")
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / "sample.csv"
            jobs = [make_job(job_id="j1"), make_job(job_id="j2")]
            self.assertEqual(run_sample(jobs, lambda job: "text", ClaudeCheck(client).apply, output=output), 0)
            self.assertFalse(output.exists())

    def test_score_needs_every_row_marked_and_90_percent(self):
        from clients.claude_sample_review import SAMPLE_HEADERS, score
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "sample.csv"

            def write(marks):
                with path.open("w", newline="", encoding="utf-8") as f:
                    writer = csv.DictWriter(f, fieldnames=SAMPLE_HEADERS)
                    writer.writeheader()
                    writer.writerows({"job_id": str(i), "reviewer_correct": m} for i, m in enumerate(marks))

            write(["yes"] * 19 + [""])
            self.assertFalse(score(path)["approved"])  # one not reviewed yet
            write(["yes"] * 18 + ["no", "no"])
            self.assertTrue(score(path)["approved"])   # 90%
            write(["yes"] * 17 + ["no"] * 3)
            self.assertFalse(score(path)["approved"])  # 85%
            self.assertFalse(score(Path(folder) / "missing.csv")["approved"])

    def test_budget_status_warns_before_the_cap(self):
        import json
        from clients.claude_api_client import ClaudeAPIClient
        with tempfile.TemporaryDirectory() as folder:
            usage = Path(folder) / "usage.json"
            client = ClaudeAPIClient(monthly_budget=50.0, usage_file=str(usage))
            self.assertEqual(client.budget_status(), "ok")
            for spent, status in ((40.0, "near_cap"), (49.9, "reached")):
                usage.write_text(json.dumps({client._month(): {"calls": 1, "cost_usd": spent}}))
                self.assertEqual(client.budget_status(), status)


class SchedulerTests(unittest.TestCase):
    class FakeNotifier:
        def __init__(self):
            self.sent = []

        def send(self, recipients, subject, body, attachments=()):
            self.sent.append((recipients, subject, body))
            return "sent"

    ENV = {"SUMMARY_RECIPIENTS": "stakeholder@example.com, newsletter@example.com",
           "FAILURE_RECIPIENTS": "stakeholder@example.com, lead@example.com"}

    def make(self, folder, now, env=None):
        from scheduling.scheduler import Scheduler
        notifier = self.FakeNotifier()
        scheduler = Scheduler(notifier=notifier, history_file=Path(folder) / "history.json",
                              env=env if env is not None else dict(self.ENV), clock=lambda: now)
        return scheduler, notifier

    @staticmethod
    def toronto(*args):
        from datetime import datetime
        from scheduling.scheduler import TIMEZONE
        return datetime(*args, tzinfo=TIMEZONE)

    def test_next_run_is_monday_8am_toronto_in_summer_and_winter(self):
        from datetime import timezone
        with tempfile.TemporaryDirectory() as folder:
            scheduler, _ = self.make(folder, self.toronto(2026, 11, 28, 10))  # Saturday
            self.assertEqual(scheduler.next_run_time, self.toronto(2026, 11, 30, 8))
            self.assertEqual(scheduler.next_run_time.astimezone(timezone.utc).hour, 13)  # EST
            summer = scheduler.get_next_run_time(self.toronto(2026, 7, 6, 8))  # exactly Monday 8 a.m.
            self.assertEqual(summer, self.toronto(2026, 7, 13, 8))
            self.assertEqual(self.toronto(2026, 7, 6, 8).astimezone(timezone.utc).hour, 12)  # EDT

    def test_is_due_only_once_on_monday_from_8am(self):
        with tempfile.TemporaryDirectory() as folder:
            scheduler, _ = self.make(folder, self.toronto(2026, 11, 30, 9))
            self.assertFalse(scheduler.is_due(self.toronto(2026, 11, 30, 7, 59)))
            self.assertFalse(scheduler.is_due(self.toronto(2026, 12, 1, 9)))
            self.assertTrue(scheduler.is_due())
            scheduler._record_run({"date": "2026-11-30", "status": "error"})
            self.assertTrue(scheduler.is_due())  # a crashed run is retried
            scheduler._record_run({"date": "2026-11-30", "status": "partial"})
            self.assertFalse(scheduler.is_due())

    def test_consecutive_failures(self):
        from scheduling.scheduler import consecutive_failures
        runs = [{"status": "partial", "failed_companies": {"x": "down"}},
                {"status": "ok", "failed_companies": {}},
                {"status": "partial", "failed_companies": {"x": "down"}},
                {"status": "error"},
                {"status": "partial", "failed_companies": {"x": "down"}},
                {"status": "partial", "failed_companies": {"x": "down", "y": "down"}}]
        self.assertEqual(consecutive_failures(runs, "x"), 3)
        self.assertEqual(consecutive_failures(runs, "y"), 1)

    def test_summary_email_lists_postings_failures_and_budget_warning(self):
        from scheduling.scheduler import CycleResult, build_summary_email
        from jobScraper.run_job_scraper import CompanyResult
        report = AnalyticsEngine([make_job()], {"acme": make_company()}).generate_report()
        cycle = CycleResult(
            "2026-11-30",
            [CompanyResult("acme", "Acme Drones"), CompanyResult("bc_hydro", "BC Hydro", ok=False, error="blocked")],
            new_jobs=[make_job(title="RPAS Pilot")], removed_jobs=[make_job(title="Old Role")], report=report,
            claude_note="Claude checks are on for new and flagged postings.",
            cost_report={"month_cost_usd": 41.0, "monthly_budget_usd": 50.0, "month_calls": 900,
                         "budget_status": "near_cap"},
            repeated_failures={"bc_hydro": 3})
        subject, body = build_summary_email(cycle)
        self.assertIn("1 new, 1 removed", subject)
        self.assertIn("RPAS Pilot", body)
        self.assertIn("Old Role", body)
        self.assertIn("$41.00 of $50.00 (82%)", body)
        self.assertIn("WARNING", body)
        self.assertIn("BC Hydro: blocked", body)
        self.assertIn("Failed 3 weeks in a row", body)
        self.assertLess(body.index("Claude checks"), body.index("could not be reached"))  # failures at the bottom
        self.assertEqual(cycle.status, "partial")

    def test_claude_waits_for_an_approved_sample(self):
        from scheduling.scheduler import claude_setting
        with tempfile.TemporaryDirectory() as folder:
            missing = Path(folder) / "sample.csv"
            self.assertFalse(claude_setting({}, missing)[0])
            use, note = claude_setting({"CLAUDE_ENABLED": "true"}, missing)
            self.assertFalse(use)
            self.assertIn("waiting for the sample review", note)

    def run_cycle_with(self, folder, scrape_result=None, scrape_error=None):
        from unittest import mock
        from scheduling import scheduler as module
        manager = CSVManager(str(Path(folder) / "companies.csv"), str(Path(folder) / "jobs.csv"))
        manager.write_companies([make_company()])
        scheduler, notifier = self.make(folder, self.toronto(2026, 11, 30, 8, 5))
        scheduler.csv_manager = manager
        patches = [
            mock.patch.object(module, "scrape", side_effect=scrape_error, return_value=scrape_result),
            mock.patch.object(module, "generate_report",
                              return_value=AnalyticsEngine([], {}).generate_report()),
            mock.patch.object(module, "USAGE_FILE", Path(folder) / "usage.json"),
            mock.patch.object(module, "REPORTS_DIR", Path(folder)),
            mock.patch.object(module, "mark_removed_jobs", return_value=[]),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        return scheduler.run_cycle(), notifier, scheduler

    def test_partial_run_sends_the_summary(self):
        from jobScraper.run_job_scraper import CompanyResult
        with tempfile.TemporaryDirectory() as folder:
            results = [CompanyResult("acme", "Acme Drones"), CompanyResult("x", "X Corp", ok=False, error="down")]
            cycle, notifier, scheduler = self.run_cycle_with(folder, scrape_result=results)
            self.assertEqual(cycle.status, "partial")
            recipients, subject, body = notifier.sent[0]
            self.assertEqual(recipients, ["stakeholder@example.com", "newsletter@example.com"])
            self.assertIn("X Corp: down", body)
            self.assertIn("Spending this month: $0.00 of $50.00", body)
            self.assertEqual(scheduler._load_history()[-1]["failed_companies"], {"x": "down"})
            self.assertIn("X Corp: down", (Path(folder) / "weekly_summary.txt").read_text())

    def test_crash_or_every_site_failing_sends_a_failure_email(self):
        from jobScraper.run_job_scraper import CompanyResult
        with tempfile.TemporaryDirectory() as folder:
            cycle, notifier, scheduler = self.run_cycle_with(folder, scrape_error=RuntimeError("disk full"))
            self.assertIsNone(cycle)
            recipients, subject, body = notifier.sent[0]
            self.assertEqual(recipients, ["stakeholder@example.com", "lead@example.com"])
            self.assertTrue(subject.startswith("FAILED"))
            self.assertIn("disk full", body)
            self.assertEqual(scheduler._load_history()[-1]["status"], "error")

        with tempfile.TemporaryDirectory() as folder:
            results = [CompanyResult("acme", "Acme Drones", ok=False, error="no network")]
            cycle, notifier, _ = self.run_cycle_with(folder, scrape_result=results)
            self.assertEqual(cycle.status, "failed")
            self.assertTrue(notifier.sent[0][1].startswith("FAILED"))
            self.assertIn("no network", notifier.sent[0][2])

    def test_without_smtp_the_email_is_saved_to_the_outbox(self):
        from scheduling.scheduler import EmailNotifier, EmailSettings
        with tempfile.TemporaryDirectory() as folder:
            notifier = EmailNotifier(EmailSettings.from_env({}), outbox_dir=Path(folder))
            result = notifier.send(["a@example.com"], "Weekly update", "body")
            self.assertIn("saved to", result)
            saved = list(Path(folder).glob("*_summary.txt"))
            self.assertEqual(len(saved), 1)
            self.assertIn("Subject: Weekly update", saved[0].read_text())


if __name__ == "__main__":
    unittest.main()
