"""
Builds the proposed company changes for the stakeholder to approve.

Lists the companies on the current list that are inactive (no open postings
saved, or their site failed on recent weekly runs) and checks each candidate
in candidateCompanies.py with the scraper: is there a careers page, and how
many postings does it list. Nothing is added to companies.csv.

Run from the project root:

    python -m seedCompanies.checkCandidates

Writes reports/proposed_companies.md.
"""
import json
import sys
from collections import Counter
from datetime import date
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.append(str(PROJECT_ROOT))

from jobScraper.job_scraper import JobScraper, looks_like_job_posting
from jobScraper.run_job_scraper import build_csv_manager
from seedCompanies.candidateCompanies import create_candidates

OUTPUT_FILE = PROJECT_ROOT / "reports" / "proposed_companies.md"
HISTORY_FILE = PROJECT_ROOT / "run_history.json"


def last_failures(history_file: Path = HISTORY_FILE) -> dict[str, str]:
    """company_id -> reason, from the most recent weekly run that completed."""
    try:
        runs = json.loads(history_file.read_text(encoding="utf-8")).get("runs", [])
    except (FileNotFoundError, ValueError):
        return {}
    for run in reversed(runs):
        if run.get("status") != "error":
            return run.get("failed_companies", {})
    return {}


def inactive_companies(companies, jobs, failures: dict[str, str]) -> list[tuple[str, str]]:
    """(name, reason) for companies with no open postings or a failing site."""
    open_counts = Counter(str(job.company_id) for job in jobs if job.is_active)
    inactive = []
    for company in companies:
        company_id = str(company.company_id)
        if company_id in failures:
            inactive.append((company.name, f"site failed on the last weekly run: {failures[company_id]}"))
        elif not open_counts[company_id]:
            inactive.append((company.name, "no open drone postings found"))
    return inactive


MAX_LINKS_CHECKED = 15  # enough to show the scraper can read the board without fetching every posting


def check_candidate(scraper: JobScraper, company) -> tuple[str, int]:
    """
    (careers URL or "", number of real postings the scraper can read). Each
    link is opened and must pass the same posting check the weekly run uses,
    so links to landing pages or shop pages are not counted.
    """
    careers_url = scraper.find_careers_url(company.website) or ""
    try:
        links = scraper.extract_job_links(careers_url) if careers_url else []
    except Exception:
        return "", 0  # the careers page could not be read
    postings = 0
    for link in links[:MAX_LINKS_CHECKED]:
        if not looks_like_job_posting(link, careers_url=careers_url, has_job_schema=True):
            continue
        scraped = scraper.extract_job_text(link)
        if looks_like_job_posting(link, title=scraped.get("title", ""), careers_url=careers_url,
                                  has_job_schema=scraped.get("has_job_schema", False)):
            postings += 1
    return careers_url, postings


def build_markdown(inactive: list[tuple[str, str]], checked: list[tuple]) -> str:
    md = f"# Proposed Company Changes - {date.today()}\n\n"
    md += ("For approval before anything is changed in companies.csv. Inactive companies stay on the list "
           "until a replacement is approved.\n\n")
    md += f"## Inactive companies on the current list ({len(inactive)})\n"
    md += "".join(f"- {name}: {reason}\n" for name, reason in inactive) or "- None\n"

    def line(c, segment, url, count) -> str:
        return (f"- {c.name} ({c.location}) - {c.industry_subcategory}. Suggested segment: {segment}."
                + (f" Careers page: {url}" if url else "") + "\n")

    groups = [
        ("Ready to add", "Careers page found and the scraper can read its postings.",
         [row for row in checked if row[3]]),
        ("Careers page found, no postings right now",
         "Could be added now; their postings will be picked up when they are listed.",
         [row for row in checked if row[2] and not row[3]]),
        ("Not proposed", "No careers page the scraper can read (site blocks scrapers or has no careers page).",
         [row for row in checked if not row[2]]),
    ]
    md += "\n# Candidate Canadian replacements\n_Segments are suggestions for the stakeholder to confirm._\n"
    for title, note, rows in groups:
        md += f"\n## {title} ({len(rows)})\n_{note}_\n\n"
        md += "".join(line(*row) for row in rows) or "- None\n"
    return md


def main() -> None:
    csv_manager = build_csv_manager()
    inactive = inactive_companies(csv_manager.read_companies(), csv_manager.read_jobs(), last_failures())

    scraper = JobScraper()
    checked = []
    for company, segment in create_candidates():
        print(f"Checking {company.name} ...")
        url, count = check_candidate(scraper, company)
        print(f"  careers page: {url or 'none'}, {count} posting(s)")
        checked.append((company, segment, url, count))

    OUTPUT_FILE.parent.mkdir(exist_ok=True)
    OUTPUT_FILE.write_text(build_markdown(inactive, checked), encoding="utf-8")
    print(f"\nSaved {OUTPUT_FILE}")


if __name__ == "__main__":
    main()
