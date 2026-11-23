# CPAN-314 Job Scraper

A pipeline that scrapes drone industry job postings from company career pages and stores them in structured CSV files for analysis.

## What it does

Reads a list of companies, finds their careers page, pulls job posting links, extracts the text, parses out structured fields, and appends each result to `jobs.csv`. Duplicates are skipped automatically using a hash-based job ID.

```
companies.csv -> find careers URL -> extract job links -> parse fields -> jobs.csv -> reports/
```

After scraping, the pipeline builds a job market report (top skills, top certifications, drone segment, region, posting freshness, companies flagged for review) under `reports/`.

---

## Dependencies

Install with pip from the project root:

```bash
pip install -r requirements.txt
```

The project uses three libraries:

- `requests` - HTTP requests for fetching pages
- `beautifulsoup4` - HTML parsing to extract links and text
- `matplotlib` - charts for the report

Python 3.10 or higher is required (uses union type hints and `match` statements).

---

## Project structure

```
cpan-314/
├── jobScraper/
│   ├── job_scraper.py       # Fetches pages, detects platforms, extracts job links and text
│   ├── job_parser.py        # Converts raw scraped text into a Job model
│   └── run_job_scraper.py   # Runs the full pipeline end to end
├── managers/
│   └── csv_manager.py       # Reads and writes companies.csv and jobs.csv
├── models/
│   ├── company.py           # Company data model
│   └── job.py               # Job data model
├── seedCompanies/
│   ├── importCompanies.py   # Defines the list of seed companies
│   └── runImport.py         # Writes seed companies to companies.csv
├── analytics/
│   └── analytics_engine.py  # Turns jobs + companies into a Report
├── tests/
│   └── test_pipeline.py     # Unit tests (no network needed)
├── companies.csv            # Input: list of companies to scrape
├── jobs.csv                 # Output: scraped and parsed job records
├── jobs_rejected.csv        # Rows removed from jobs.csv because they were not job postings
├── reports/                 # Output: report (Markdown, HTML) and charts
└── requirements.txt
```

---

## How to run

All commands are run from the project root.

### Run the job scraper

Reads every company from `companies.csv`, scrapes their careers page, and appends new jobs to `jobs.csv`.

```bash
python -m jobScraper.run_job_scraper
```

Progress is printed as it goes. Jobs that are already in `jobs.csv` or are missing required fields are skipped with a reason printed.

```
Company: Drone Delivery Canada | https://dronedeliverycanada.com
  Careers URL: https://dronedeliverycanada.com/careers/
  Found 4 job link(s).
  Saved: [Senior] Software Engineer
  Skipped (duplicate): Flight Operations Technician
  1/4 jobs saved for Drone Delivery Canada.
```

Pages that are not a single job posting (careers landing pages, benefits pages and so on) are skipped. A page counts as a posting when it publishes schema.org `JobPosting` data or its URL has the shape of one posting (for example `/jobs/<id>`).

When scraping finishes, the report is written to `reports/job_market_report.md`, `reports/job_market_report.html` and `reports/visualizations/`.

`active_jobs.json` stores the job posting URLs that were confirmed active during the latest scrape. The scheduler uses this file to detect postings that have disappeared.

### Run the scheduler

The scheduler automatically runs the scraping pipeline and processes the results.

Run it from the project root

```bash
python -m scheduling.scheduler
```

The scheduler stays running and waits for its configured trigger.

In production, the scraping cycle is scheduled for:

```
Monday at 8:00 AM
Timezone: America/Toronto
```

The production trigger is:

```python
trigger=CronTrigger(
    day_of_week="mon",
    hour=8,
    minute=0,
    timezone="America/Toronto"
)
```

APScheduler may print a message stating that another execution was skipped because the maximum number of running instances was reached. This is expected because the scheduler uses:

```python
max_instances=1
```

which prevents two scraping cycles from running at the same time.

## What the scheduler does

Each scheduled cycle performs the following steps:

```
1. Reads jobs.csv before scraping
2. Runs jobScraper.run_job_scraper
3. Reads jobs.csv again
4. Loads reports/active_jobs.json
5. Detects newly added jobs
6. Tracks jobs missing from current career pages
7. Confirms removals after two consecutive missing runs
8. Verifies the analytics report
9. Generates reports/weekly_summary.txt
```

New jobs are detected by comparing the job IDs in jobs.csv before and after the scrape.

## Missing and removed jobs

The scheduler does not immediately mark a job as removed when it disappears.

Instead, each historical job is compared against the current URLs stored in `active_jobs.json`.

The scheduler stores this state in:

`reports/job_status.json`

For example:

```json
{
    "example_job_id": {
        "missing_runs": 1,
        "removed": false
    }
}
```

The removal process is:

```
Job exists this week
→ missing_runs = 0

Job missing once
→ missing_runs = 1

Job missing again on the next scheduled run
→ missing_runs = 2
→ job confirmed removed
```

If the job appears again before reaching two consecutive missing runs, its counter is reset to 0.

Companies that were not successfully scraped are skipped during missing-job checks so that a scraper failure does not automatically mark all of their jobs as removed.

## Weekly summary

After each successful scheduler cycle, a summary is written to:

`reports/weekly_summary.txt`

The summary contains:

- number of new postings

- company and title of each new posting

- direct job links

- number of confirmed removed postings

- company and title of each removed posting

- direct job links

- path to the full HTML analytics report

### Rebuild the report without scraping

```bash
python -m jobScraper.run_job_scraper --report-only
```

### Re-parse the jobs already saved

Re-fetches every job in `jobs.csv` and re-parses it with the current parser. A row is only updated if its page still shows the same job title; postings that were taken down are left as they are.

```bash
python -m jobScraper.run_job_scraper --refresh
```

### Run the tests

```bash
python -m unittest discover tests -v
```

### Seed or reset the companies list

Overwrites `companies.csv` with the hardcoded list of seed companies defined in `seedCompanies/importCompanies.py`.

```bash
python -m seedCompanies.runImport
```

This is a full overwrite, not an append. Any manual additions to `companies.csv` will be lost unless they are also added to `importCompanies.py`.

---

## How to update companies

To add a new company, open `seedCompanies/importCompanies.py` and add a new `Company(...)` entry to the list inside `create_companies()`. Then re-run the seed import.


Example:

```python
Company(
    company_id=generate_company_id("Example Drones"),
    name="Example Drones",
    website="https://www.exampledrones.com",
    industry_highlevel="Drone Manufacturing",
    industry_subcategory="Commercial Drones",
    category="North American Drone Maker",
    location="Austin, TX, USA",
    date_added=current_date,
    last_validated=current_date
),
```

Then add the company to `DRONE_SEGMENTS` at the top of the same file with its segment (`Commercial`, `Defense`, `Dual use` or `Other`) and whether a person should review it. A company left out of `DRONE_SEGMENTS` is saved as `Other` and flagged for review.

---

## How to update jobs

`jobs.csv` is written to automatically each time the scraper runs. You do not edit it directly in normal use.

- New jobs are appended. Existing jobs (matched by `job_id`) are never overwritten.
- To do a full re-scrape and replace all jobs, delete `jobs.csv` before running the scraper. It will be recreated with headers on the next run.
- To clear jobs for a specific company only, open `jobs.csv`, filter by `company_name`, delete those rows, and re-run the scraper.

---

## Data models

### Company (`models/company.py`)

Represents a single company in `companies.csv`.

Required fields for a valid company: `company_id`, `name`, `website`.

`drone_segment` is one of `Commercial`, `Defense`, `Dual use` or `Other`. `needs_review` marks companies whose place in the drone industry is unclear; they are listed in the report under "Companies Flagged for Review".

`validate_url()` and `get_careers_page()` are stubs and not currently implemented. Career page discovery is handled by `JobScraper.find_careers_url()` in `job_scraper.py`.

---

### Job (`models/job.py`)

Represents a single job posting in `jobs.csv`.


Required fields for a valid job: `company_name`, `company_website`, `job_url`.

`extract_skills()` and `extract_certifications()` return the comma-separated strings as Python lists. `validate_data()` checks that the three required fields are non-empty before a record is written.

---

### CSVManager (`managers/csv_manager.py`)

Handles all reads and writes for `companies.csv` and `jobs.csv`.

On initialization it creates either file with the correct headers if it does not already exist, and caches all existing `job_id` values in memory so duplicate checks are fast.

Key methods:

The scraper uses `append_job()` during a run so that progress is saved incrementally rather than held in memory until the end.
