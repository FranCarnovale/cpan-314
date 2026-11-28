# CPAN-314 Job Scraper

A pipeline that scrapes drone industry job postings from company career pages and stores them in structured CSV files for analysis.

## What it does

Reads a list of companies, finds their careers page, pulls job posting links, extracts the text, parses out structured fields, and appends each result to `jobs.csv`. Duplicates are skipped automatically using a hash-based job ID.

```
companies.csv -> find careers URL -> extract job links -> parse fields -> jobs.csv -> reports/
```

After scraping, the pipeline builds a job market report (top skills, top certifications, drone segment, region, posting freshness, companies and jobs flagged for review) under `reports/`.

---

## Dependencies

Install with pip from the project root:

```bash
pip install -r requirements.txt
```

The project uses four libraries:

- `requests` - HTTP requests for fetching pages
- `beautifulsoup4` - HTML parsing to extract links and text
- `matplotlib` - charts for the report
- `anthropic` - the Claude API, only needed when running with `--claude`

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
├── clients/
│   └── claude_api_client.py # Claude API checks, with a monthly budget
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

Some companies list their jobs on a hosted job board instead of their own site. The scraper recognises these from the careers page and reads the board's public job feed:

- **Rippling** (for example Draganfly, Kraken Robotics)
- **BambooHR** (for example Volatus Aerospace)
- **SAP SuccessFactors** (large employers such as Hydro One and Hydro-Québec)

Utilities (companies with `industry_highlevel` set to `Utility`) post mostly unrelated jobs, so their job boards are searched for "drone", "RPAS" and "UAV", and only postings that mention drones are kept.

Pages that are not a single job posting (careers landing pages, benefits pages and so on) are skipped. A page counts as a posting when it publishes schema.org `JobPosting` data or its URL has the shape of one posting (for example `/jobs/<id>`).

When scraping finishes, the report is written to `reports/job_market_report.md`, `reports/job_market_report.html` and `reports/visualizations/`. A short list of everything that needs a person to check it is also written to `reports/flagged_for_review.md`, ready to go into the weekly summary email.

### Scrape only some companies

```bash
python -m jobScraper.run_job_scraper --companies draganfly volatus_aerospace
```

### Check postings with Claude

```bash
python -m jobScraper.run_job_scraper --claude
```

With `--claude`, every new posting is also sent to Claude, which checks the certifications, skills, experience level and salary that the keyword search found. On `--refresh`, only jobs already flagged for review are sent again. The rules it follows:

- Certifications must be right. When a posting asks for one without naming it exactly, it is kept as "(unspecified)" and the job is flagged for review.
- Salary is only filled in when the posting states it. It is never estimated.
- When Claude and the keyword search disagree on certifications, or Claude is unsure, the job is flagged for review.

Claude needs an API key in `ANTHROPIC_API_KEY` (or a profile from `ant auth login`). Spending is tracked per month in `claude_usage.json` and stops at a $50 budget; change `MONTHLY_BUDGET_USD` in `clients/claude_api_client.py` to adjust it. Without `--claude`, nothing is sent to the API.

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

Career page discovery is handled by `JobScraper.find_careers_url()` in `job_scraper.py`.

---

### Job (`models/job.py`)

Represents a single job posting in `jobs.csv`.


Required fields for a valid job: `company_name`, `company_website`, `job_url`.

`extract_skills()` and `extract_certifications()` return the comma-separated strings as Python lists. `validate_data()` checks that the three required fields are non-empty before a record is written.

`needs_review` and `review_reason` mark jobs a person should check, for example a certification that is asked for but not named exactly ("FAA (unspecified)", "Drone pilot licence (unspecified)"). They are listed in the report under "Jobs Flagged for Review" and in `reports/flagged_for_review.md`.

`post_date` is the date the employer posted the job, when the posting page states it. `scraped_date` is the date our scraper first found the job; the report labels it "first seen" so it is not mistaken for the posted date.

---

### CSVManager (`managers/csv_manager.py`)

Handles all reads and writes for `companies.csv` and `jobs.csv`.

On initialization it creates either file with the correct headers if it does not already exist, adds any new columns to an older `jobs.csv`, and caches all existing `job_id` values in memory so duplicate checks are fast.

Key methods:

The scraper uses `append_job()` during a run so that progress is saved incrementally rather than held in memory until the end.
