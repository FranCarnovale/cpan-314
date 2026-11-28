from collections import Counter
from statistics import mean
from typing import List
from models import Job, Report, Company
from datetime import date

class AnalyticsEngine:
    MIN_ANNUAL_SALARY = 10_000

    NEWEST_POSTINGS = 20

    def __init__(self, jobs: List[Job], companies_data: dict[str, Company]):
        # Postings the employer has taken down are kept in jobs.csv for the
        # record but left out of the analysis.
        self.jobs = [job for job in jobs if job.is_active]
        self.removed_jobs = [job for job in jobs if not job.is_active]
        self.companies_data = companies_data

    def generate_report(self) -> Report:
        return Report(
            report_type="Job Market",
            date_generated=self._get_today(),
            top_skills=self._get_top_skills(),
            top_certifications=self._get_top_certifications(),
            salary_analysis=self._get_salary_analysis(),
            industry_breakdown=self._get_industry_breakdown(),
            regional_breakdown=self._get_regional_breakdown(),
            segment_breakdown=self._get_segment_breakdown(),
            posting_freshness=self._get_posting_freshness(),
            review_flags=self._get_review_flags(),
            job_review_flags=self._get_job_review_flags(),
            newest_postings=self._get_newest_postings(),
            companies_hiring=len({str(job.company_id) for job in self.jobs}),
        )

    # Helpers
    def _get_today(self) -> date:
        return date.today()

    def _company_for(self, job: Job) -> Company | None:
        return self.companies_data.get(str(job.company_id))

    def _get_segment_breakdown(self) -> dict:
        # Jobs per drone segment (Commercial / Defense / Dual use / Other), using the company's segment.
        counter = Counter()
        for job in self.jobs:
            company = self._company_for(job)
            segment = company.drone_segment if company else "Other"
            counter.update([segment])
        return {segment: counter.get(segment, 0) for segment in Company.SEGMENTS}

    def _days_since(self, value: str) -> int | None:
        try:
            return (self._get_today() - date.fromisoformat((value or "")[:10])).days
        except ValueError:
            return None

    def _get_posting_freshness(self) -> dict:
        # How fresh the jobs are. Many career pages do not publish a posting
        # date, so the date our scraper first saw the job is reported too. The
        # two are kept apart and labelled so "first seen" is never read as the
        # employer's posting date.
        posted_ages = [age for job in self.jobs if (age := self._days_since(job.post_date)) is not None]
        seen_ages = [age for job in self.jobs if (age := self._days_since(job.scraped_date)) is not None]

        return {
            "Jobs with an employer posted date": len(posted_ages),
            "Jobs without an employer posted date": len(self.jobs) - len(posted_ages),
            "Average days since employer posted": round(mean(posted_ages), 1) if posted_ages else "n/a",
            "Employer posted in last 30 days": sum(1 for age in posted_ages if age <= 30),
            "Average days since first seen (by our scraper)": round(mean(seen_ages), 1) if seen_ages else "n/a",
            "First seen (by our scraper) in last 30 days": sum(1 for age in seen_ages if age <= 30),
            "Postings taken down by the employer (not counted above)": len(self.removed_jobs),
        }

    def _get_newest_postings(self) -> list[dict]:
        # Newest active postings for the job board page. Uses the employer's
        # posted date when known, otherwise the date we first saw the posting.
        def newest_first(job: Job) -> str:
            return (job.post_date or job.scraped_date or "")[:10]

        return [
            {
                "title": job.title,
                "company": job.company_name,
                "location": job.location or "Not stated",
                "url": job.job_url,
                "date": newest_first(job),
                "date_label": "Posted" if job.post_date else "First seen",
            }
            for job in sorted(self.jobs, key=newest_first, reverse=True)[:self.NEWEST_POSTINGS]
        ]

    def _get_job_review_flags(self) -> list[dict]:
        # Jobs a person should check, for example a certification that is asked
        # for but not named exactly.
        return [
            {"company": job.company_name, "title": job.title, "url": job.job_url, "reason": job.review_reason}
            for job in self.jobs if job.needs_review
        ]

    def _get_review_flags(self) -> dict:
        # Companies a person should check: unclear segment, or not in companies.csv at all.
        job_counts = Counter(str(job.company_id) for job in self.jobs)
        flags = {}
        for company_id, company in self.companies_data.items():
            if company.needs_review:
                flags[company.name] = f"{company.drone_segment}, {job_counts.get(company_id, 0)} job(s)"
        for company_id, count in job_counts.items():
            if company_id not in self.companies_data:
                flags[company_id] = f"not in companies.csv, {count} job(s)"
        return flags
    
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
            # Anything under MIN_ANNUAL_SALARY is not a yearly salary (an hourly
            # rate or an unrelated dollar figure) and would distort the averages.
            if job.salary_min >= self.MIN_ANNUAL_SALARY and job.salary_max >= job.salary_min:
                mins.append(job.salary_min)
                maxs.append(job.salary_max)

        return {
            "average_min_salary": round(mean(mins)) if mins else "n/a",
            "average_max_salary": round(mean(maxs)) if maxs else "n/a",
            "jobs_total": len(self.jobs),
            "jobs_with_salary": len(mins),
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

        return dict(counter.most_common())
    
    def _get_regional_breakdown(self) -> dict:
        counter = Counter()

        for job in self.jobs:
            location = job.location.strip() if job.location else "Unknown"
            counter.update([location])

        return dict(counter.most_common())