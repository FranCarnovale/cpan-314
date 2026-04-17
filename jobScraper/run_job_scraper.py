import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.append(str(PROJECT_ROOT))

from jobScraper.job_scraper import JobScraper
from jobScraper.job_parser import JobParser
from managers.csv_manager import CSVManager


def main() -> None:
    """
    Full pipeline: reads companies.csv → scrapes career pages → writes to jobs.csv.
    """
    csv_manager = CSVManager(
        companies_file=str(PROJECT_ROOT / "companies.csv"),
        jobs_file=str(PROJECT_ROOT / "jobs.csv"),
    )

    companies = csv_manager.read_companies()
    scraper = JobScraper()
    parser = JobParser()

    print(f"Loaded {len(companies)} companies.")

    for company in companies:
        print(f"\n{'=' * 70}")
        print(f"Company: {company.name} | {company.website}")

        careers_url = scraper.find_careers_url(company.website)
        if not careers_url:
            print(f"  No careers page found — skipping.")
            continue

        print(f"  Careers URL: {careers_url}")

        job_links = scraper.extract_job_links(careers_url)
        print(f"  Found {len(job_links)} job link(s).")

        saved = 0
        for job_url in job_links:
            scraped = scraper.extract_job_text(job_url)

            if not scraped.get("title") and not scraped.get("job_text"):
                print(f"  Skipping {job_url} — no content extracted.")
                continue

            job = parser.parse(scraped, company)

            try:
                csv_manager.append_job(job)
                print(f"  Saved: [{job.experience_level or '?'}] {job.title or job_url}")
                saved += 1
            except ValueError as error:
                print(f"  Skipped: {error}")

        print(f"  {saved}/{len(job_links)} jobs saved for {company.name}.")

    print("\nScraping complete.")


if __name__ == "__main__":
    main()
