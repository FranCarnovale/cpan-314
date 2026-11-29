import json
import subprocess
import sys

from apscheduler.schedulers.blocking import BlockingScheduler
from apscheduler.triggers.cron import CronTrigger
from managers.csv_manager import CSVManager
from pathlib import Path
from utils.logger import Logger

class Scheduler:
    def __init__(self, is_active: bool = True):
        self.is_active = is_active
        self.logger = Logger()
        self.scheduler = BlockingScheduler(timezone="America/Toronto")
        self.status_file = Path("reports/job_status.json")
        self.active_jobs_file = Path("reports/active_jobs.json")
        self.scrape_status_file = Path("reports/scrape_status.json")
        self.company_status_file = Path("reports/company_status.json")

    def get_scrape_status(self):
        if not self.scrape_status_file.exists():
            raise RuntimeError("Scrape status file not found.")

        with self.scrape_status_file.open("r", encoding="utf-8") as f:
            return json.load(f)

    def load_company_status(self):
        if not self.company_status_file.exists():
            return {}
        try:
            with self.company_status_file.open("r", encoding="utf-8") as f:
                return json.load(f)
        except (json.JSONDecodeError, OSError):
            self.logger.log_error(
                f"Failed to load company status from "
                f"{self.company_status_file}. Starting fresh."
            )
            return {}

    def save_company_status(self, status):
        self.company_status_file.parent.mkdir(parents=True, exist_ok=True)

        with self.company_status_file.open("w", encoding="utf-8") as f:
            json.dump(status, f, indent=4)

    def track_company_failures(self, active_jobs, failed_companies):
        status = self.load_company_status()

        for company_name in active_jobs:
            company_status = status.setdefault(
                company_name,
                {
                    "failed_runs": 0,
                    "flagged": False
                }
            )
            company_status["failed_runs"] = 0

        for company_name in failed_companies:
            company_status = status.setdefault(
                company_name,
                {
                    "failed_runs": 0,
                    "flagged": False
                }
            )
            company_status["failed_runs"] += 1

            self.logger.log_warning(
                f"Company scrape failed for "
                f"{company_status['failed_runs']} consecutive run(s): "
                f"{company_name}"
            )

            if company_status["failed_runs"] >= 3:
                company_status["flagged"] = True

                self.logger.log_warning(
                    f"Company flagged after 3 consecutive failures: "
                    f"{company_name}"
                )

        self.save_company_status(status)

        return sorted(
            [
                company_name
                for company_name, company_status in status.items()
                if company_status["flagged"]
            ]
        )

    def schedule_scraping_cycle(self):
        if not self.is_active:
            self.logger.log_info("Scheduler is inactive. Skipping scheduling.")
            return

        self.scheduler.add_job(
            self.run_cycle,
            trigger=CronTrigger(day_of_week="mon", hour=8, minute=0, timezone="America/Toronto"),
            #trigger="interval",       # Just for testing purposes
            #minutes=1,                # Just for testing purposes
            id="weekly_scraping_cycle",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )
        
        self.logger.log_info("Weekly scraping cycle scheduled for Monday at 8:00 AM.")
        self.logger.log_info("Scheduler started. Press Ctrl+C to exit.")

        try:
            self.scheduler.start()
        except (KeyboardInterrupt, SystemExit):
            self.logger.log_info("Scheduler stopped.")
        
    def get_job_snapshot(self):
        csv_manager = CSVManager()
        jobs = csv_manager.read_jobs()
        
        return {
            job.job_id: job for job in jobs    
        }
    
    def get_active_jobs(self):
        if not self.active_jobs_file.exists():
            raise RuntimeError("Active jobs file not found.")

        with self.active_jobs_file.open("r", encoding="utf-8") as f:
            return json.load(f)

    def load_job_status(self):
        if not self.status_file.exists():
            return {}
        try:
            with self.status_file.open("r", encoding="utf-8") as f:
                return json.load(f)
        except (json.JSONDecodeError, OSError):
            self.logger.log_error(f"Failed to load job status from {self.status_file}. Starting fresh.")
            return {}

    def save_job_status(self, status: dict):
        self.status_file.parent.mkdir(parents=True, exist_ok=True)
        with self.status_file.open("w", encoding="utf-8") as f:
            json.dump(status, f, indent=4)
    
    def run_cycle(self):
        self.logger.log_info("Starting weekly scraping cycle.")
        
        try:
            # Jobs before scraping
            before_jobs = self.get_job_snapshot()

            # Run scraper
            self.trigger_scraping()
            
            # Jobs after scraping
            after_jobs = self.get_job_snapshot()

            active_jobs = self.get_active_jobs()

            scrape_status = self.get_scrape_status()

            failed_companies = scrape_status.get("failed_companies", [])

            flagged_companies = self.track_company_failures(active_jobs, failed_companies)

            # Find jobs that did not exist before scraping
            new_job_ids = set(after_jobs) - set(before_jobs)
            new_jobs = sorted(
                [after_jobs[job_id] for job_id in new_job_ids],
                key=lambda job: (job.company_name, job.title)
            )

            removed_jobs = self.track_missing_jobs(after_jobs, active_jobs)

            self.trigger_analytics()

            self.send_completion_notification(new_jobs, removed_jobs, failed_companies, flagged_companies)

            self.logger.log_info("Weekly scraping cycle completed successfully.")
        except Exception as e:
            self.logger.log_error(f"Error occurred while running the cycle: {e}")

    
    def trigger_scraping(self):
        self.logger.log_info("Starting job scraper.")
        
        if self.active_jobs_file.exists():
            self.active_jobs_file.unlink()  # Remove the file to ensure fresh data is generated
        
        if self.scrape_status_file.exists():
            self.scrape_status_file.unlink()  # Remove the file to ensure fresh data is generated

        result = subprocess.run([sys.executable, "-m", "jobScraper.run_job_scraper"])
        
        if result.returncode != 0:
            self.logger.log_error("Scraping failed.")
            raise RuntimeError("Job scraper failed.")
        
        if not self.active_jobs_file.exists():
            raise RuntimeError("Active jobs file not found after scraping.")
        
        if not self.scrape_status_file.exists():
            raise RuntimeError("Scrape status file not found after scraping.")
        
        self.logger.log_info("Job scraper completed.")

    def track_missing_jobs(self, jobs, active_jobs):
        status = self.load_job_status()
        removed_jobs = []

        for job_id, job in jobs.items():
            if job.company_name not in active_jobs:
                continue

            active_urls = set(active_jobs[job.company_name])
            job_status = status.setdefault(job_id, {"missing_runs": 0, "removed": False})

            if job.job_url in active_urls:
                job_status["missing_runs"] = 0
                job_status["removed"] = False
            else:
                job_status["missing_runs"] += 1
                self.logger.log_warning(f"Job missing for {job_status['missing_runs']} run(s): {job.company_name} - {job.title}")
                if job_status["missing_runs"] >= 2 and not job_status["removed"]:
                    job_status["removed"] = True
                    removed_jobs.append(job)
                    self.logger.log_info(f"Job marked as removed: {job.company_name} - {job.title}")
        self.save_job_status(status)
        return sorted(removed_jobs, key=lambda job: (job.company_name, job.title))

    def trigger_analytics(self):
        report_path = Path("reports/job_market_report.html")

        if report_path.exists():
            self.logger.log_info(f"Analytics report verified: {report_path}")
        else:
            self.logger.log_error("Analytics report verification failed. Report file not found.")
            raise RuntimeError("Analytics report not found.")

    def send_completion_notification(self, new_jobs, removed_jobs, failed_companies, flagged_companies):
        summary_lines = []
        summary_lines.append('Drone Job Analytics - Weekly Summary')
        summary_lines.append(('=' * 40) + '\n')
        summary_lines.append(f"New postings found: {len(new_jobs)}\n")
        if new_jobs:
            for job in new_jobs:
                summary_lines.append(f"{job.company_name} - {job.title}\nLink: {job.job_url}\n")
        else:
            summary_lines.append("No new postings found this week.\n")

        summary_lines.append(f"Removed postings: {len(removed_jobs)}\n")
        if removed_jobs:
            for job in removed_jobs:
                summary_lines.append(f"{job.company_name} - {job.title}\nLink: {job.job_url}\n")
        else:
            summary_lines.append("No postings were confirmed removed this week.\n")

        summary_lines.append(
            f"Companies that failed to scrape: "
            f"{len(failed_companies)}\n"
        )

        if failed_companies:
            for company_name in failed_companies:
                summary_lines.append(f"- {company_name}")
            summary_lines.append("")
        else:
            summary_lines.append("All company sites were processed successfully.\n")

        summary_lines.append(
            f"Companies flagged for repeated failures: "
            f"{len(flagged_companies)}\n"
        )

        if flagged_companies:
            for company_name in flagged_companies:
                summary_lines.append(f"- {company_name}")
            summary_lines.append("")
        else:
            summary_lines.append("No companies are currently flagged for repeated failures.\n")
        
        summary_lines.append("Full report: reports/job_market_report.html")

        summary = "\n".join(summary_lines)
        print(f"\n{summary}")

        summary_path = Path("reports/weekly_summary.txt")
        summary_path.parent.mkdir(parents=True, exist_ok=True)
        summary_path.write_text(summary, encoding="utf-8")

        self.logger.log_info(f"Weekly summary generated {summary_path}.")

if __name__ == "__main__":
    scheduler = Scheduler()
    scheduler.schedule_scraping_cycle()