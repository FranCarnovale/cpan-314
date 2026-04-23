from collections import Counter
from statistics import mean
from typing import List
from models import Job, Report, Company
from datetime import date

class AnalyticsEngine:
    def __init__(self, jobs: List[Job], companies_data: dict[str, Company]):
        self.jobs = jobs
        self.companies_data = companies_data

    def generate_report(self) -> Report:
        return Report(
            report_type="Job Market",
            date_generated=self._get_today(),
            top_skills=self._get_top_skills(),
            top_certifications=self._get_top_certifications(),
            salary_analysis=self._get_salary_analysis(),
            industry_breakdown=self._get_industry_breakdown(),
            regional_breakdown=self._get_regional_breakdown()
        )
    
    # Helpers
    def _get_today(self) -> date:
        return date.today()
    
    def _get_top_skills(self) -> dict:
        counter = Counter()

        for job in self.jobs:
            skills = job.extract_skills()
            counter.update(skills)

        return dict(counter.most_common(10))
    
    def _get_top_certifications(self) -> dict:
        counter = Counter()

        for job in self.jobs:
            certs = job.extract_certifications()
            counter.update(certs)

        return dict(counter.most_common(10))
    
    def _get_salary_analysis(self) -> dict:
        mins = []
        maxs = []

        for job in self.jobs:
            if job.salary_min > 0:
                mins.append(job.salary_min)
            if job.salary_max > 0:
                maxs.append(job.salary_max)

        return {
            "average_min_salary": mean(mins) if mins else 0,
            "average_max_salary": mean(maxs) if maxs else 0,
            "count": len(self.jobs),
            "with_salary": len(mins),
        }
    
    def _get_industry_breakdown(self) -> dict:
        counter = Counter()

        for job in self.jobs:
            company: Company = self.companies_data.get(str(job.company_id))
            if company:
                industry = company.industry_highlevel or "Unknown"
            else:
                industry = "Unknown"
            counter.update([industry])

        return dict(counter)
    
    def _get_regional_breakdown(self) -> dict:
        counter = Counter()

        for job in self.jobs:
            location = job.location.strip() if job.location else "Unknown"
            counter.update([location])

        return dict(counter)