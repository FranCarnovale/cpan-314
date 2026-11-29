# CPAN-314 Job Scraper

A pipeline that scrapes drone industry job postings from company career pages and stores them in structured CSV files for analysis.

## What it does

Reads a list of companies, finds their careers page, pulls job posting links, extracts the text, parses out structured fields, and appends each result to `jobs.csv`. Duplicates are skipped automatically using a hash-based job ID.

```
companies.csv -> find careers URL -> extract job links -> parse fields -> jobs.csv -> reports/
```

After scraping, the pipeline builds a job market report (top skills, top certifications, drone segment, region, posting freshness, companies and jobs flagged for review) under `reports/`.

Once a week the scheduler runs the whole pipeline on its own, marks postings that employers have taken down, and emails a summary of new and removed postings.

---

## Dependencies

Install with pip from the project root:

```bash
pip install -r requirements.txt
```

The project uses five libraries:

- `requests` - HTTP requests for fetching pages
- `beautifulsoup4` - HTML parsing to extract links and text
- `matplotlib` - charts for the report
- `anthropic` - the Claude API, only needed when Claude checks are turned on
- `tzdata` - time zone data so the weekly run uses Toronto time on any system

Email is sent with Python's built-in `smtplib`, so no extra library is needed for it.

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
│   ├── runImport.py         # Writes seed companies to companies.csv
│   ├── candidateCompanies.py # Proposed replacement companies (not scraped)
│   └── checkCandidates.py   # Checks the proposed companies, writes reports/proposed_companies.md
├── analytics/
│   └── analytics_engine.py  # Turns jobs + companies into a Report
├── clients/
│   ├── claude_api_client.py # Claude API checks, with a monthly budget
│   └── claude_sample_review.py # 20-posting sample review before Claude is turned on
├── scheduling/
│   └── scheduler.py         # Weekly run: scrape, report, summary email
├── .github/workflows/
│   └── weekly-scrape.yml    # Runs the scheduler every Monday on GitHub's servers
├── tests/
│   └── test_pipeline.py     # Unit tests (no network needed)
├── companies.csv            # Input: list of companies to scrape
├── jobs.csv                 # Output: scraped and parsed job records
├── jobs_rejected.csv        # Rows removed from jobs.csv because they were not job postings
├── reports/                 # Output: report (Markdown, HTML), job board page and charts
├── run_history.json         # Created by the weekly run: one line per run, used to spot failing sites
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

If one company's site fails, the run notes it and carries on with the next company.

Postings that employers take down are tracked by the weekly run (see below), not by a manual scraper run.

When scraping finishes, the report is written to `reports/job_market_report.md`, `reports/job_market_report.html` and `reports/visualizations/`. `reports/job_board_page.html` is a simple page with the main charts and the 20 newest postings, the starting point for putting the report on the job board. A short list of everything that needs a person to check it is also written to `reports/flagged_for_review.md`, ready to go into the weekly summary email.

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

Claude needs an API key in `ANTHROPIC_API_KEY` (or a profile from `ant auth login`). Use a key from the organization's Claude account so billing goes there, not to a personal account. Spending is tracked per month in `claude_usage.json` and stops at a $50 budget; change `MONTHLY_BUDGET_USD` in `clients/claude_api_client.py` to adjust it. Once 80% of the budget is used, the weekly email warns that the cap is close. Without `--claude`, nothing is sent to the API.

### Sample review before turning Claude on

Before Claude is used on the weekly run, a person checks its work on a sample of 20 saved postings, mixed across drone pilot, maintenance and engineering roles:

```bash
python -m clients.claude_sample_review --run
```

This writes `reports/claude_sample_review.csv` showing the keyword result and Claude's result side by side. Nothing in `jobs.csv` is changed. The reviewer fills in `reviewer_correct` with `yes` or `no` for each posting (and `reviewer_notes` if needed), then:

```bash
python -m clients.claude_sample_review --score
```

The sample is approved when every posting is marked and at least 90% are correct. The weekly run only uses Claude when `CLAUDE_ENABLED=true` is set and the sample is approved; otherwise the email says Claude is waiting for the review.

### Rebuild the report without scraping

```bash
python -m jobScraper.run_job_scraper --report-only
```

### Re-parse the jobs already saved

Re-fetches every job in `jobs.csv` and re-parses it with the current parser. A row is only updated if its page still shows the same job title; postings that were taken down are left as they are.

```bash
python -m jobScraper.run_job_scraper --refresh
```

### Weekly run (scheduler)

Every Monday at 8 a.m. Toronto time the scheduler scrapes every company, marks removed postings, rebuilds the report and emails a summary. The summary goes to the stakeholder and the newsletter coordinator, and the latest one is also saved to `reports/weekly_summary.txt`. It covers:

- new postings and postings removed by employers
- totals, and how many jobs and companies are flagged for review (with `flagged_for_review.md` and the HTML report attached)
- whether Claude checks are on, and Claude spending for the month, with a warning when it is close to the cap
- at the bottom, any companies whose site could not be reached. A company that has failed three weeks in a row is marked so someone can decide whether to keep it.

If the whole run fails (a crash, or no site could be read), a failure email goes to the stakeholder and the team lead instead.

```bash
python -m scheduling.scheduler --once --dry-run   # run now, save the emails to reports/outbox/ instead of sending
python -m scheduling.scheduler --once             # run now and send the emails
python -m scheduling.scheduler                    # keep running and wait for each Monday 8 a.m.
```

`--companies` limits a test run to some company_ids, as with the scraper. Every run is recorded in `run_history.json`.

#### Removed postings

A posting is not marked as removed the first time it disappears. Each weekly run compares the saved postings with what each careers page lists now, and counts in `reports/job_status.json` how many runs in a row each posting has been missing:

```
Listed this week          -> missing_runs = 0
Missing once              -> missing_runs = 1
Missing on the next run   -> missing_runs = 2, posting marked removed
```

A removed posting gets a `removed_date` in `jobs.csv` and is left out of the report. If it is listed again, its count goes back to 0 and it becomes active again. Companies whose site could not be read are skipped, so a site that is down never makes its postings look removed.

Email settings are read from environment variables. When `SMTP_HOST` or `EMAIL_FROM` is missing, emails are saved to `reports/outbox/` instead of being sent.

| Variable | Meaning |
|---|---|
| `SMTP_HOST`, `SMTP_PORT` | Mail server (port 587 uses STARTTLS, 465 uses SSL) |
| `SMTP_USERNAME`, `SMTP_PASSWORD` | Mail server login |
| `EMAIL_FROM` | Sender address |
| `SUMMARY_RECIPIENTS` | Comma-separated: stakeholder and newsletter coordinator |
| `FAILURE_RECIPIENTS` | Comma-separated: stakeholder and team lead |
| `CLAUDE_ENABLED` | `true` to use Claude on the weekly run (after the sample is approved) |
| `ANTHROPIC_API_KEY` | The organization's Claude API key |

### Hosting the weekly run

The weekly run is set up to run on GitHub Actions (`.github/workflows/weekly-scrape.yml`), so it does not depend on anyone's computer. GitHub starts it at 12:00 and 13:00 UTC on Mondays, which covers 8 a.m. Toronto time in summer and in winter; the scheduler's `--if-due` check makes sure only one run happens. After the run, the updated `jobs.csv`, report, run history and Claude usage are committed back to the repository.

To turn it on:

1. Push the branch with the workflow to the repository's default branch (scheduled workflows only run from there).
2. In the repository, open Settings > Secrets and variables > Actions and add the email variables above and `ANTHROPIC_API_KEY` as secrets, and `CLAUDE_ENABLED` as a variable.
3. Use the "Run workflow" button on the Actions tab for a first manual run.

To run it on a server instead, call `python -m scheduling.scheduler --once --if-due` from cron every hour on Mondays, or leave `python -m scheduling.scheduler` running.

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

### Replacing inactive companies

Replacements are proposed first and only added once approved. `seedCompanies/candidateCompanies.py` holds the proposed Canadian companies. To check them:

```bash
python -m seedCompanies.checkCandidates
```

This writes `reports/proposed_companies.md`. It lists the companies on the current list that have no open postings or whose site failed on the last weekly run, and sorts the candidates into those whose postings the scraper can read, those with a careers page but no postings right now, and those it cannot read. Once a company is approved, copy its entry into `create_companies()` and `DRONE_SEGMENTS` in `importCompanies.py` and re-run the seed import.

---

## How to update jobs

`jobs.csv` is written to automatically each time the scraper runs. You do not edit it directly in normal use.

- New jobs are appended. Existing jobs (matched by `job_id`) are never overwritten.
- Postings that employers take down are kept with a `removed_date` rather than deleted.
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

`removed_date` is the date the weekly run found the posting gone from the employer's site. It is blank while the posting is still listed, and removed postings are left out of the report.

`post_date` is the date the employer posted the job, when the posting page states it. `scraped_date` is the date our scraper first found the job; the report labels it "first seen" so it is not mistaken for the posted date.

---

### CSVManager (`managers/csv_manager.py`)

Handles all reads and writes for `companies.csv` and `jobs.csv`.

On initialization it creates either file with the correct headers if it does not already exist, adds any new columns to an older `jobs.csv`, and caches all existing `job_id` values in memory so duplicate checks are fast.

Key methods:

The scraper uses `append_job()` during a run so that progress is saved incrementally rather than held in memory until the end.
