# CPAN-314 Job Scraper

A pipeline that scrapes drone industry job postings from company career pages and stores them in structured CSV files for analysis.

## What it does

Reads a list of companies, finds their careers page, pulls job posting links, extracts the text, parses out structured fields, and appends each result to `jobs.csv`. Duplicates are skipped automatically using a hash-based job ID.

```
companies.csv -> find careers URL -> extract job links -> parse fields -> jobs.csv
```

---

## Dependencies

Install with pip from the project root:

```bash
pip install -r requirements.txt
```

The project uses two libraries:

- `requests` - HTTP requests for fetching pages
- `beautifulsoup4` - HTML parsing to extract links and text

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
├── companies.csv            # Input: list of companies to scrape
├── jobs.csv                 # Output: scraped and parsed job records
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
