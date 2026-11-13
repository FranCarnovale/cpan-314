import re
from utils.logger import Logger
from models import Job

class DataValidator:
    def __init__(self, min_skills: int = 1, required_fields: list | None = None, 
                 validation_rules: dict | None = None, logger: Logger | None = None):
        self.min_skills = min_skills
        self.required_fields = required_fields or [
            "company_name", "company_website", "job_url", "title"
        ]
        self.validation_rules = validation_rules or {}
        self.logger = logger or Logger()

    def validate_job(self, job: Job) -> bool:
        for field in self.required_fields:
            value = getattr(job, field, None)
            if value is None:
                self.logger.log_warning(f"Job missing required field: {field}")
                return False
            if isinstance(value, str) and not value.strip():
                self.logger.log_warning(f"Job has empty required field: {field}")
                return False
            
        if len(job.extract_skills()) < self.min_skills:
            self.logger.log_warning(f"Job '{job.title}' has fewer than {self.min_skills} skill(s)")
            return False
        
        if job.salary_min < 0 or job.salary_max < 0:
            self.logger.log_warning(f"Job '{job.title}' has invalid salary range")
            return False
    
        if job.salary_max and job.salary_min and job.salary_max < job.salary_min:
            self.logger.log_warning(f"Job '{job.title}' has salary_max less than salary_min")
            return False
        return True

    def check_data_completeness(self, job: Job) -> float:
        fields_to_check = [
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
        ]
        completed = 0
        for field in fields_to_check:
            value = getattr(job, field, None)

            if value is None:
                continue

            if isinstance(value, str):
                if value.strip():
                    completed += 1
            elif isinstance(value, (int, float)):
                if value != 0:
                    completed += 1
            else:
                completed += 1

        completeness = completed / len(fields_to_check)
        self.logger.log_info(
            f"Job '{job.title}' completeness score: {completeness:.2f}"
        )
        return completeness

    def flag_for_review(self, job: Job):
        completeness = self.check_data_completeness(job)
        self.logger.log_warning(
            f"Job flagged for review: {job.title} | "
            f"Company: {job.company_name} | "
            f"URL: {job.job_url} | "
            f"Completeness: {completeness:.2f}"
        )

    def sanitize_text(self, text: str) -> str:
        if text is None:
            return ""

        cleaned = text.strip()
        cleaned = re.sub(r"\s+", " ", cleaned)
        cleaned = re.sub(r"[^\w\s,\-./()&]", "", cleaned)

        return cleaned