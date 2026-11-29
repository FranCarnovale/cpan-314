import argparse
import sys
import json
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.append(str(PROJECT_ROOT))

from jobScraper.job_scraper import JobScraper, looks_like_job_posting
from jobScraper.job_parser import JobParser
from analytics.analytics_engine import AnalyticsEngine
from managers.csv_manager import CSVManager


def build_csv_manager() -> CSVManager:
    return CSVManager(
        companies_file=str(PROJECT_ROOT / "companies.csv"),
        jobs_file=str(PROJECT_ROOT / "jobs.csv"),
    )


def scrape(csv_manager: CSVManager) -> None:
    """
    Reads companies.csv, scrapes career pages and appends new jobs to jobs.csv.
    Also saves the active job URLs found during this run.
    """
    companies = csv_manager.read_companies()
    scraper = JobScraper()
    parser = JobParser()

    active_jobs = {}
    failed_companies = []
    
    print(f"Loaded {len(companies)} companies.")

    for company in companies:
        print(f"\n{'=' * 70}")
        print(f"Company: {company.name} | {company.website}")

        try:
            careers_url = scraper.find_careers_url(company.website)
            if not careers_url:
                print(f"  No careers page found — skipping.")
                failed_companies.append(company.name)
                continue

            print(f"  Careers URL: {careers_url}")

            try:
                job_links = scraper.extract_job_links(careers_url)
            except Exception as e:
                print(f"  Failed to extract job links: {e}")
                failed_companies.append(company.name)
                continue

            print(f"  Found {len(job_links)} job link(s).")

            if not job_links:
                print(f"  No job links found for {company.name}.")
            
            valid_job_urls = []

            saved = 0
            for job_url in job_links:
                try:
                    # Skip links that cannot be a posting before spending a request on them.
                    if not looks_like_job_posting(job_url, careers_url=careers_url, has_job_schema=True):
                        print(f"  Skipped (careers page, not a posting): {job_url}")
                        continue
                    
                    # The careers page currently lists this posting.
                    valid_job_urls.append(job_url)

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

                    job = parser.parse(scraped, company)

                    try:
                        csv_manager.append_job(job)
                        print(f"  Saved: [{job.experience_level or '?'}] {job.title or job_url}")
                        saved += 1
                    except ValueError as error:
                        print(f"  Skipped: {error}")
                except Exception as e:
                    print(f"  Failed to process job {job_url}: {e}")
                    continue
            active_jobs[company.name] = valid_job_urls

            print(f"  {saved}/{len(job_links)} jobs saved for {company.name}.")
        except Exception as e:
            print(f"  Company scrape failed for {company.name}: {e}")
            failed_companies.append(company.name)
            continue

    reports_dir = PROJECT_ROOT / "reports"
    reports_dir.mkdir(exist_ok=True)
    active_jobs_path = reports_dir / "active_jobs.json"
    active_jobs_path.write_text(json.dumps(active_jobs, indent=4), encoding="utf-8")
    print(f"\nActive jobs snapshot saved to {active_jobs_path}.")

    scrape_status_path = reports_dir / "scrape_status.json"
    scrape_status = { "failed_companies": failed_companies }
    scrape_status_path.write_text(json.dumps(scrape_status, indent=4), encoding="utf-8")
    print(f"Scrape status saved to {scrape_status_path}.")
    print("\nScraping complete.")


def refresh(csv_manager: CSVManager) -> None:
    """
    Re-fetches every job already in jobs.csv and re-parses it with the current
    parser, so old rows pick up parser fixes, locations and posting dates.

    A row is only updated when its page still shows the same job title. Postings
    that were taken down, moved or replaced are left exactly as they are.
    """
    companies = {str(company.company_id): company for company in csv_manager.read_companies()}
    jobs = csv_manager.read_jobs()
    scraper = JobScraper()
    parser = JobParser()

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
        jobs[index] = fresh
        updated += 1
        print(f"  [{index + 1}/{len(jobs)}] refreshed: {job.title}")

    csv_manager.write_jobs(jobs)
    print(f"\nRefresh complete: {updated} updated, {unchanged} kept as they were.")


def generate_report(csv_manager: CSVManager) -> None:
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
    charts = report.export_visualizations(str(reports_dir / "visualizations"))

    print(f"Report saved to {reports_dir} ({len(jobs)} jobs, {len(charts)} charts).")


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
    args = arg_parser.parse_args()

    csv_manager = build_csv_manager()

    if args.refresh:
        refresh(csv_manager)
    elif not args.report_only:
        scrape(csv_manager)

    generate_report(csv_manager)


if __name__ == "__main__":
    main()