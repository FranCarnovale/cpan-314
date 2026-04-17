# jobScraper

Scrapes company career pages and writes structured job postings to `jobs.csv`.

## How it works

```
companies.csv → find_careers_url() → extract_job_links() → extract_job_text() → JobParser → jobs.csv
```

1. Reads all companies from `companies.csv`
2. For each company, discovers their careers page from the `website` field
3. Extracts all job posting URLs from the careers page
4. Scrapes each job posting for raw text and title
5. Parses the raw text into structured fields
6. Appends each job to `jobs.csv` via `CSVManager`

## Usage

Run from the project root:

```bash
python -m jobScraper.run_job_scraper
```

## Files

| File | Purpose |
|------|---------|
| `job_scraper.py` | HTTP scraping — fetches pages, detects platforms, extracts job links and text |
| `job_parser.py` | Parsing — converts raw scraped text into a `Job` model object |
| `run_job_scraper.py` | Pipeline runner — wires everything together end to end |

---

## job_scraper.py — `JobScraper`

Handles all web requests and HTML parsing. Respects `robots.txt` and adds polite delays between requests.

**Supported platforms:**
- **Lever** (`jobs.lever.co`)
- **Greenhouse** (`boards.greenhouse.io`)
- **Workday** (`myworkdayjobs.com`)
- **Custom** — general heuristic fallback for any other career page

**Key methods:**

`find_careers_url(website)` → `str | None`
- Tries 10 common URL suffixes (`/careers`, `/jobs`, `/join-us`, etc.)
- Falls back to scraping the homepage for any link containing "career", "jobs", "join us"

`extract_job_links(careers_url)` → `list[str]`
- Detects the platform and uses the appropriate link extraction strategy
- Returns deduplicated list of job posting URLs

`extract_job_text(job_url)` → `dict`
- Returns `{ job_url, title, job_text, platform }`
- Strips scripts/styles and extracts clean readable text

---

## job_parser.py — `JobParser`

Converts the raw dict from `extract_job_text()` plus a `Company` object into a `Job` model ready to write to CSV.

`parse(scraped, company)` → `Job`

**Field extraction:**

| Field | Method |
|-------|--------|
| `job_id` | MD5 hash of job URL + company_id (stable and unique) |
| `location` | Detects Remote / Hybrid first, then matches 25+ Canadian and US cities |
| `employment_type` | Regex for Full-time, Part-time, Contract, Internship |
| `experience_level` | Regex across title + body: Intern → Junior → Mid → Senior → Lead → Director |
| `salary_min / salary_max` | Handles `$80,000–$100,000` and `$80k–$100k` patterns |
| `skills_required` | Matches 40+ drone/tech skills (Python, ROS, LiDAR, PX4, OpenCV, etc.) |
| `certifications_required` | Matches RPAS, Part 107, Transport Canada, P.Eng, PMP, AWS Certified, etc. |
| `scraped_date` | Today's date (ISO format), set automatically |
| `post_date` | Left blank — not reliably extractable from job text |

---

## run_job_scraper.py

Orchestrates the full pipeline. For each company it prints progress as it goes:

```
======================================================================
Company: Drone Delivery Canada | https://dronedeliverycanada.com
  Careers URL: https://dronedeliverycanada.com/careers/
  Found 4 job link(s).
  Saved: [Senior] Software Engineer
  Saved: [Junior] Flight Operations Technician
  ...
  2/4 jobs saved for Drone Delivery Canada.
```

Jobs that are duplicates (same `job_id` already in `jobs.csv`) or missing required fields are skipped with a reason printed.
