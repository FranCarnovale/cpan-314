import csv
from pathlib import Path
from models import Job, Company

class CSVManager:
    def __init__(self, companies_file: str = 'companies.csv', jobs_file: str = 'jobs.csv', personnel_file: str = 'personnel.csv'):
        self.COMPANIES_HEADERS = [
            "company_id",
            "name",
            "website",
            "industry_highlevel",
            "industry_subcategory",
            "category",
            "location",
            "date_added",
            "last_validated",
            "drone_segment",
            "needs_review",
        ]
        self.JOBS_HEADERS = [
            "job_id",
            "company_id",
            "company_name",
            "company_website",
            "job_url",
            "title",
            "skills_required",
            "certifications_required",
            "experience_level",
            "salary_min",
            "salary_max",
            "location",
            "employment_type",
            "post_date",
            "scraped_date",
            "needs_review",
            "review_reason",
            "removed_date",
        ]
        self.jobs_file_path = Path(jobs_file)
        self.companies_file_path = Path(companies_file)
        self.personnel_file_path = Path(personnel_file)

        self._ensure_file_exists(self.companies_file_path, self.COMPANIES_HEADERS)
        self._ensure_file_exists(self.jobs_file_path, self.JOBS_HEADERS)
        self._upgrade_headers(self.jobs_file_path, self.JOBS_HEADERS)

        self._job_ids = self._get_existing_job_ids() # cache existing job IDs for better performance

    def _ensure_file_exists(self, file_path: Path, headers: list[str]):
        if not file_path.exists():
            with file_path.open("w", newline="", encoding="utf-8") as f:
                writer = csv.DictWriter(f, fieldnames=headers)
                writer.writeheader()

    def _upgrade_headers(self, file_path: Path, headers: list[str]):
        # A file written before new columns were added is rewritten once with
        # the full header, so appended rows line up with their columns.
        with file_path.open("r", newline="", encoding="utf-8") as f:
            existing = next(csv.reader(f), [])
        if existing != headers and set(existing) <= set(headers):
            self._write_csv(file_path, headers, self._read_csv(file_path))

    def has_job(self, job_id: str) -> bool:
        return job_id in self._job_ids

    def _get_existing_job_ids(self) -> set[str]:
        return {row["job_id"] for row in self._read_csv(self.jobs_file_path) if row.get("job_id")}

    def _read_csv(self, file_path: Path):
        with file_path.open("r", newline="", encoding="utf-8") as f:
            return list(csv.DictReader(f))

    def _write_csv(self, file_path: Path, headers: list[str], rows: list[dict]):
        with file_path.open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=headers)
            writer.writeheader()
            for row in rows:
                writer.writerow({h: row.get(h, "") for h in headers})

    def write_jobs(self, jobs: list[Job]):
        seen = set()
        valid_jobs = []
        for job in jobs:
            if job.validate_data() and job.job_id not in seen:
                seen.add(job.job_id)
                valid_jobs.append(job)
        
        self._write_csv(self.jobs_file_path, self.JOBS_HEADERS, [job.to_csv_row() for job in valid_jobs])
        self._job_ids = self._get_existing_job_ids() # update cache after writing

    def write_companies(self, companies: list[Company]):
        self._write_csv(self.companies_file_path, self.COMPANIES_HEADERS, [company.to_csv_row() for company in companies])

    def read_jobs(self) -> list[Job]:
        valid_jobs = []
        for row in self._read_csv(self.jobs_file_path):
            # CSV values are text; salaries must be numbers for the analytics comparisons.
            row["salary_min"] = float(row["salary_min"] or 0)
            row["salary_max"] = float(row["salary_max"] or 0)
            job = Job(**row)
            if job.validate_data():
                valid_jobs.append(job)
        return valid_jobs

    def read_companies(self) -> list[Company]:
        return [Company(**row) for row in self._read_csv(self.companies_file_path)]

    def append_job(self, job: Job):
        if not job.validate_data():
            raise ValueError("Job is missing required fields")
        
        # prevent duplicate jobs
        if job.job_id in self._job_ids:
            raise ValueError(f"Job with ID {job.job_id} already exists")

        with self.jobs_file_path.open("a", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=self.JOBS_HEADERS)
            writer.writerow(job.to_csv_row())
        
        self._job_ids.add(job.job_id)

    def backup_data(self):
        pass