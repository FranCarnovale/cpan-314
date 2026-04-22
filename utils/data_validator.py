import logger
from models import Job

class DataValidator:
    def __init__(self, min_skills: int, required_fields: list, validation_rules: dict):
        self.min_skills = min_skills
        self.required_fields = required_fields or [
            "company_name", "company_website", "url", "title"
        ]
        self.validation_rules = validation_rules

    def validate_job(self, job: Job) -> bool:
        for field in self.required_fields:
            value = getattr(job, field, None)
            if value is None:
                logger.log_warning(f"Job missing required field: {field}")
                return False
            if isinstance(value, str) and not value.strip():
                logger.log_warning(f"Job has empty required field: {field}")
                return False
        if len(job.extract_skills()) < self.min_skills:
            logger.log_warning(f"Job '{job.title}' has fewer than {self.min_skills} skill(s)")
            return False
        return True

    def check_data_completeness(self, job: Job) -> float:
        pass

    def flag_for_review(self, job: Job):
        pass

    def sanitize_text(self, text: str) -> str:
        pass