import csv

class Job:
    def __init__(self, job_id: str, company_id: str, company_name: str, company_website: str, job_url: str, title: str,
                 skills_required: str, certifications_required: str, experience_level: str, salary_min: float,
                 salary_max: float, location: str, employment_type: str, post_date: str, scraped_date: str,
                 needs_review: str | bool = False, review_reason: str = "", removed_date: str = ""):
        self.job_id = job_id
        self.company_id = company_id
        self.company_name = company_name
        self.company_website = company_website
        self.job_url = job_url
        self.title = title
        self.skills_required = skills_required
        self.certifications_required = certifications_required
        self.experience_level = experience_level
        self.salary_min = salary_min
        self.salary_max = salary_max
        self.location = location
        self.employment_type = employment_type
        self.post_date = post_date
        self.scraped_date = scraped_date
        # Set when a person should check the job (for example a certification
        # that is asked for but not named exactly). review_reason says why.
        self.needs_review = str(needs_review).strip().lower() in ("true", "1", "yes")
        self.review_reason = review_reason or ""
        # Date the weekly run found the posting gone from the employer's site.
        # Blank while the posting is still listed.
        self.removed_date = removed_date or ""

        self.REQUIRED_JOB_FIELDS = [
            "company_name",
            "company_website",
            "job_url",
        ]

    def extract_skills(self) -> list[str]:
        return [skill.strip() for skill in self.skills_required.split(",") if skill.strip()]
    
    def extract_certifications(self) -> list[str]:
        return [cert.strip() for cert in self.certifications_required.split(",") if cert.strip()]
    
    def set_review(self, reasons: list[str]) -> None:
        reasons = [reason for reason in dict.fromkeys(reasons) if reason]
        self.needs_review = bool(reasons)
        self.review_reason = "; ".join(reasons)

    @property
    def is_active(self) -> bool:
        return not self.removed_date

    def validate_data(self) -> bool:
        for field in self.REQUIRED_JOB_FIELDS:
            if not getattr(self, field):
                return False
        return True
    
    def to_csv_row(self) -> dict[str, str]:
        return {
            "job_id": self.job_id,
            "company_id": self.company_id,
            "company_name": self.company_name,
            "company_website": self.company_website,
            "job_url": self.job_url,
            "title": self.title,
            "skills_required": self.skills_required,
            "certifications_required": self.certifications_required,
            "experience_level": self.experience_level,
            "salary_min": self.salary_min,
            "salary_max": self.salary_max,
            "location": self.location,
            "employment_type": self.employment_type,
            "post_date": self.post_date,
            "scraped_date": self.scraped_date,
            "needs_review": str(self.needs_review),
            "review_reason": self.review_reason,
            "removed_date": self.removed_date,
        }