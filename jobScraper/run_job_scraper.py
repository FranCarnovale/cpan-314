import argparse
import json
import sys
from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.append(str(PROJECT_ROOT))

from jobScraper.job_scraper import JobScraper, looks_like_job_posting
from jobScraper.job_parser import JobParser, canonicalize_certifications, is_drone_related, review_reasons
from analytics.analytics_engine import AnalyticsEngine
from clients.claude_api_client import ClaudeAPIClient, BudgetExceededError
from managers.csv_manager import CSVManager
from models import Job

# Large employers with a drone program (utilities) post mostly unrelated jobs.
# Only their postings that mention drones are kept.
DRONE_SEARCH_TERMS = ["drone", "RPAS", "UAV"]


def is_drone_program_employer(company) -> bool:
    return (company.industry_highlevel or "").strip().lower() == "utility"


class ClaudeCheck:
    """
    Runs the Claude check on a job and merges the answer into it. Turns itself
    off for the rest of the run if the monthly budget is reached or a call fails
    in a way that will not fix itself (missing package or key).
    """

    def __init__(self, client: ClaudeAPIClient | None):
        self.client = client
        self.checked = 0

    @property
    def enabled(self) -> bool:
        return self.client is not None

    def apply(self, job: Job, job_text: str) -> bool:
        """Returns True only when Claude answered and the result was merged."""
        if not self.enabled:
            return False
        try:
            result = self.client.extract_job_data(job_text, title=job.title, company_name=job.company_name)
        except BudgetExceededError as error:
            print(f"  {error}")
            self.client = None
            return False
        except (ImportError, ValueError) as error:
            print(f"  Claude check skipped for {job.title}: {error}")
            if isinstance(error, ImportError):
                self.client = None
            return False
        except Exception as error:  # network or API errors: keep the keyword result
            print(f"  Claude check failed for {job.title}: {error}")
            return False

        merge_claude_result(job, result)
        self.checked += 1
        return True


def merge_claude_result(job: Job, result: dict) -> None:
    """
    Combines the keyword result with Claude's. Certifications follow Claude
    (its names are normalised to the same labels); any disagreement is flagged
    for review. Skills are combined. Experience and salary are only filled in
    where the keyword parser left them blank.
    """
    keyword_certs = job.extract_certifications()
    claude_certs = []
    for name in result.get("certifications", []):
        labels = canonicalize_certifications(name)
        label = labels[0] if labels and "(unspecified)" not in name else name.strip()
        if label and label not in claude_certs:
            claude_certs.append(label)

    reasons = []
    if set(claude_certs) != set(keyword_certs):
        reasons.append("certifications differ between keyword search ({}) and Claude ({})".format(
            ", ".join(keyword_certs) or "none", ", ".join(claude_certs) or "none"))
    job.certifications_required = ", ".join(claude_certs)

    skills = job.extract_skills()
    known = {skill.lower() for skill in skills}
    skills += [skill for skill in result.get("skills", []) if skill and skill.lower() not in known]
    job.skills_required = ", ".join(skills)

    job.experience_level = job.experience_level or result.get("experience_level", "")
    if not job.salary_min and result.get("salary_min"):
        job.salary_min, job.salary_max = result["salary_min"], result["salary_max"]

    if result.get("uncertain"):
        reasons.append("Claude: " + (result.get("uncertain_reason") or "unsure about this posting"))

    job.set_review(review_reasons(job) + reasons)


def build_csv_manager() -> CSVManager:
    return CSVManager(
        companies_file=str(PROJECT_ROOT / "companies.csv"),
        jobs_file=str(PROJECT_ROOT / "jobs.csv"),
    )


@dataclass
class CompanyResult:
    """
    What happened to one company in a scraping run. ok is False when the site
    could not be read, so its saved postings are left untouched.
    """
    company_id: str
    name: str
    ok: bool = True
    error: str = ""
    job_links: list[str] = field(default_factory=list)
    new_jobs: list[Job] = field(default_factory=list)


def scrape(csv_manager: CSVManager, claude: ClaudeCheck | None = None,
           only: list[str] | None = None) -> list[CompanyResult]:
    """
    Reads companies.csv, scrapes career pages and appends new jobs to jobs.csv.
    With Claude turned on, each new posting is also checked by Claude.
    only: limit the run to these company_ids.

    Returns one CompanyResult per company. A company whose site fails is
    recorded and the run carries on with the next one.
    """
    companies = csv_manager.read_companies()
    if only:
        companies = [company for company in companies if company.company_id in only]
    scraper = JobScraper()
    parser = JobParser()
    claude = claude or ClaudeCheck(None)
    saved_counts = Counter(str(job.company_id) for job in csv_manager.read_jobs() if job.is_active)

    print(f"Loaded {len(companies)} companies.")

    results = []
    for company in companies:
        print(f"\n{'=' * 70}")
        print(f"Company: {company.name} | {company.website}")
        result = CompanyResult(str(company.company_id), company.name)
        try:
            _scrape_company(company, result, scraper, parser, csv_manager, claude,
                            has_saved_jobs=saved_counts[str(company.company_id)] > 0)
        except Exception as error:  # one broken site must not stop the weekly run
            result.ok, result.error = False, f"unexpected error: {error}"
        if not result.ok:
            print(f"  Failed: {result.error}")
        results.append(result)

    print("\nScraping complete.")
    return results


def _scrape_company(company, result: CompanyResult, scraper: JobScraper, parser: JobParser,
                    csv_manager: CSVManager, claude: ClaudeCheck, has_saved_jobs: bool) -> None:
    careers_url = scraper.find_careers_url(company.website)
    if not careers_url:
        result.ok, result.error = False, "no careers page found (site down or moved)"
        return

    print(f"  Careers URL: {careers_url}")

    drone_only = is_drone_program_employer(company)
    try:
        job_links = scraper.extract_job_links(careers_url, keywords=DRONE_SEARCH_TERMS if drone_only else None)
    except Exception as error:
        result.ok, result.error = False, f"could not read the careers page: {error}"
        return
    print(f"  Found {len(job_links)} job link(s)." + (" (drone roles only)" if drone_only else ""))

    # A page that loads but lists nothing is more often a changed page layout
    # than a company with no openings. If we already have postings for this
    # company, treat it as a failure rather than start marking them removed.
    if not job_links and has_saved_jobs:
        result.ok, result.error = False, "careers page listed no postings; saved postings kept"
        return
    result.job_links = list(job_links)

    saved = 0
    for job_url in job_links:
        # Skip links that cannot be a posting before spending a request on them.
        if not looks_like_job_posting(job_url, careers_url=careers_url, has_job_schema=True):
            print(f"  Skipped (careers page, not a posting): {job_url}")
            continue

        # Already saved: no need to fetch the page again.
        if csv_manager.has_job(parser._generate_job_id(company.company_id, job_url)):
            print(f"  Skipped (already saved): {job_url}")
            continue

        scraped = scraper.extract_job_text(job_url)

        if not scraped.get("title") and not scraped.get("job_text"):
            print(f"  Skipping {job_url} — no content extracted.")
            continue

        if not looks_like_job_posting(
            job_url,
            title=scraped.get("title", ""),
            careers_url=careers_url,
            has_job_schema=scraped.get("has_job_schema", False),
        ):
            print(f"  Skipped (not a job posting): {scraped.get('title') or job_url}")
            continue

        if drone_only and not is_drone_related(scraped.get("title", ""), scraped.get("job_text", "")):
            print(f"  Skipped (not a drone role): {scraped.get('title') or job_url}")
            continue

        job = parser.parse(scraped, company)

        if csv_manager.has_job(job.job_id):
            print(f"  Skipped (already saved): {job.title or job_url}")
            continue

        claude.apply(job, scraped.get("job_text", ""))

        try:
            csv_manager.append_job(job)
            flag = "  (flagged for review)" if job.needs_review else ""
            print(f"  Saved: [{job.experience_level or '?'}] {job.title or job_url}{flag}")
            result.new_jobs.append(job)
            saved += 1
        except ValueError as error:
            print(f"  Skipped: {error}")

    print(f"  {saved}/{len(job_links)} new jobs saved for {company.name}.")


# A posting must be missing from this many runs in a row before it counts as
# removed, so one bad page load does not take it off the board.
REMOVAL_CONFIRM_RUNS = 2
JOB_STATUS_FILE = PROJECT_ROOT / "reports" / "job_status.json"


def mark_removed_jobs(csv_manager: CSVManager, results: list[CompanyResult], today: str | None = None,
                      status_file: Path = JOB_STATUS_FILE, confirm_runs: int = REMOVAL_CONFIRM_RUNS) -> list[Job]:
    """
    Counts, per posting, how many runs in a row it has been missing from its
    company's careers page (kept in reports/job_status.json). Once it reaches
    confirm_runs, the posting gets removed_date = today; the newly removed
    postings are returned. Only companies whose page was read successfully are
    checked, so a site that is down never makes its postings look removed. A
    posting that shows up again has its count reset and is made active again.
    """
    today = today or date.today().isoformat()
    try:
        status = json.loads(Path(status_file).read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        status = {}

    listed = {result.company_id: set(result.job_links) for result in results if result.ok}
    jobs = csv_manager.read_jobs()
    removed, changed = [], False
    for job in jobs:
        links = listed.get(str(job.company_id))
        if links is None:
            continue
        job_status = status.setdefault(job.job_id, {"missing_runs": 0, "removed": False})
        if job.job_url in links:
            job_status.update(missing_runs=0, removed=False)
            if not job.is_active:
                job.removed_date = ""
                changed = True
        elif job.is_active:
            job_status["missing_runs"] += 1
            if job_status["missing_runs"] >= confirm_runs:
                job_status["removed"] = True
                job.removed_date = today
                removed.append(job)
                changed = True

    Path(status_file).parent.mkdir(parents=True, exist_ok=True)
    Path(status_file).write_text(json.dumps(status, indent=4, sort_keys=True), encoding="utf-8")
    if changed:
        csv_manager.write_jobs(jobs)
    return removed


def refresh(csv_manager: CSVManager, claude: ClaudeCheck | None = None) -> None:
    """
    Re-fetches every job already in jobs.csv and re-parses it with the current
    parser, so old rows pick up parser fixes, locations and posting dates.
    With Claude turned on, only jobs that were flagged for review are sent to
    Claude again; postings rarely change, so the rest are not rechecked.

    A row is only updated when its page still shows the same job title. Postings
    that were taken down, moved or replaced are left exactly as they are.
    """
    companies = {str(company.company_id): company for company in csv_manager.read_companies()}
    jobs = csv_manager.read_jobs()
    scraper = JobScraper()
    parser = JobParser()
    claude = claude or ClaudeCheck(None)

    updated = unchanged = 0
    for index, job in enumerate(jobs):
        company = companies.get(str(job.company_id))
        scraped = scraper.extract_job_text(job.job_url) if company else {}
        same_posting = bool(job.title) and scraped.get("title", "").strip().lower() == job.title.strip().lower()

        if not same_posting or not scraped.get("job_text"):
            unchanged += 1
            print(f"  [{index + 1}/{len(jobs)}] kept as is (page gone or changed): {job.title}")
            continue

        fresh = parser.parse(scraped, company)
        fresh.job_id = job.job_id
        fresh.scraped_date = job.scraped_date  # keep the date the job was first seen
        fresh.post_date = fresh.post_date or job.post_date
        if job.needs_review or fresh.needs_review:
            claude.apply(fresh, scraped.get("job_text", ""))
        jobs[index] = fresh
        updated += 1
        print(f"  [{index + 1}/{len(jobs)}] refreshed: {job.title}")

    csv_manager.write_jobs(jobs)
    print(f"\nRefresh complete: {updated} updated, {unchanged} kept as they were.")


def generate_report(csv_manager: CSVManager):
    """
    Builds the job market report from jobs.csv and companies.csv and saves it
    as Markdown and HTML, plus charts, under reports/.
    """
    jobs = csv_manager.read_jobs()
    companies = {str(company.company_id): company for company in csv_manager.read_companies()}

    report = AnalyticsEngine(jobs, companies).generate_report()

    reports_dir = PROJECT_ROOT / "reports"
    reports_dir.mkdir(exist_ok=True)
    (reports_dir / "job_market_report.md").write_text(report.to_markdown(), encoding="utf-8")
    (reports_dir / "job_market_report.html").write_text(report.to_html(), encoding="utf-8")
    # A short stand-alone list of everything a person should check, for the weekly email.
    (reports_dir / "flagged_for_review.md").write_text(report.review_list_markdown(), encoding="utf-8")
    charts = report.export_visualizations(str(reports_dir / "visualizations"))
    # Preview of the report as a simple job board page (charts and newest postings).
    (reports_dir / "job_board_page.html").write_text(report.to_job_board_html("visualizations"), encoding="utf-8")

    print(f"Report saved to {reports_dir} ({len(jobs)} jobs, {len(charts)} charts, "
          f"{len(report.review_flags)} companies and {len(report.job_review_flags)} jobs flagged for review).")
    return report


def main() -> None:
    """
    Full pipeline: companies.csv → scrape career pages → jobs.csv → report.
    """
    arg_parser = argparse.ArgumentParser(description="Scrape drone industry jobs and build the report.")
    group = arg_parser.add_mutually_exclusive_group()
    group.add_argument("--report-only", action="store_true",
                       help="skip scraping and rebuild the report from the existing CSV files")
    group.add_argument("--refresh", action="store_true",
                       help="re-fetch and re-parse the jobs already in jobs.csv instead of looking for new ones")
    arg_parser.add_argument("--claude", action="store_true",
                            help="also check new postings (and flagged ones on --refresh) with the Claude API; "
                                 "stops at the monthly budget")
    arg_parser.add_argument("--companies", nargs="+", metavar="COMPANY_ID",
                            help="only scrape these company_ids from companies.csv")
    args = arg_parser.parse_args()

    csv_manager = build_csv_manager()
    claude = ClaudeCheck(ClaudeAPIClient(usage_file=str(PROJECT_ROOT / "claude_usage.json")) if args.claude else None)

    if args.refresh:
        refresh(csv_manager, claude)
    elif not args.report_only:
        # Removed postings are only tracked by the weekly run (scheduling/scheduler.py),
        # so a manual run does not count towards the runs needed to confirm a removal.
        scrape(csv_manager, claude, only=args.companies)

    if claude.checked:
        report = claude.client.get_cost_report() if claude.client else {}
        print(f"Claude checked {claude.checked} posting(s). This month: "
              f"${report.get('month_cost_usd', 0):.2f} of ${report.get('monthly_budget_usd', 0):.2f} used.")

    generate_report(csv_manager)


if __name__ == "__main__":
    main()
