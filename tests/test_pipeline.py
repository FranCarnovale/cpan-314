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
        self.assertEqual(freshness["jobs_with_posting_date"], 1)
        self.assertEqual(freshness["jobs_without_posting_date"], 2)
        self.assertEqual(freshness["average_days_since_posted"], 10)
        self.assertEqual(freshness["first_seen_in_last_30_days"], 2)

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


if __name__ == "__main__":
    unittest.main()
