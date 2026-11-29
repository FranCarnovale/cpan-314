"""
Weekly scraping cycle.

Every Monday at 8 a.m. (Toronto time) the scheduler:
1. scrapes every company's careers page for new postings,
2. marks postings as removed once they have been missing from their
   company's careers page for two runs in a row,
3. rebuilds the job market report, and
4. emails a summary of new and removed postings to the stakeholder and the
   newsletter coordinator.

If the whole run fails, a failure email goes to the stakeholder and the team
lead instead. If only some company sites cannot be reached, the summary still
goes out and lists those companies at the bottom; a company that has failed
three weeks in a row is marked so someone can decide whether to keep it.

The run is meant to be started by a hosted service (see the GitHub Actions
workflow in .github/workflows/weekly-scrape.yml), not someone's laptop.

Run from the project root:

    python -m scheduling.scheduler --once            # run the cycle now
    python -m scheduling.scheduler --once --if-due   # only if it is Monday 8 a.m. or later and not done today
    python -m scheduling.scheduler                   # keep running and wait for each Monday
    python -m scheduling.scheduler --once --dry-run  # save the emails to reports/outbox/ instead of sending

Email settings come from environment variables; see README.
"""
from __future__ import annotations

import argparse
import json
import os
import smtplib
import sys
import time
import traceback
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from email.message import EmailMessage
from pathlib import Path
from typing import Callable
from zoneinfo import ZoneInfo

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.append(str(PROJECT_ROOT))

from clients.claude_api_client import ClaudeAPIClient
from clients.claude_sample_review import ACCURACY_TARGET, score as score_claude_sample
from jobScraper.run_job_scraper import (ClaudeCheck, CompanyResult, build_csv_manager, generate_report,
                                        mark_removed_jobs, scrape)

TIMEZONE = ZoneInfo("America/Toronto")
RUN_WEEKDAY = 0  # Monday
RUN_HOUR = 8
REPEATED_FAILURE_RUNS = 3      # flag a company after this many failed runs in a row
MAX_LISTED_POSTINGS = 50       # longer lists are cut in the email; the full list is in the report
HISTORY_RUNS_KEPT = 104        # two years of weekly runs

HISTORY_FILE = PROJECT_ROOT / "run_history.json"
USAGE_FILE = PROJECT_ROOT / "claude_usage.json"
REPORTS_DIR = PROJECT_ROOT / "reports"
OUTBOX_DIR = REPORTS_DIR / "outbox"
ATTACHMENTS = ["job_market_report.html", "flagged_for_review.md"]


# Email

def _split_addresses(value: str) -> list[str]:
    return [address.strip() for address in (value or "").split(",") if address.strip()]


@dataclass
class EmailSettings:
    host: str = ""
    port: int = 587
    username: str = ""
    password: str = ""
    sender: str = ""
    summary_recipients: list[str] = field(default_factory=list)   # stakeholder + newsletter coordinator
    failure_recipients: list[str] = field(default_factory=list)   # stakeholder + team lead

    @classmethod
    def from_env(cls, env=None) -> "EmailSettings":
        env = os.environ if env is None else env
        return cls(
            host=env.get("SMTP_HOST", ""),
            port=int(env.get("SMTP_PORT") or 587),
            username=env.get("SMTP_USERNAME", ""),
            password=env.get("SMTP_PASSWORD", ""),
            sender=env.get("EMAIL_FROM", ""),
            summary_recipients=_split_addresses(env.get("SUMMARY_RECIPIENTS", "")),
            failure_recipients=_split_addresses(env.get("FAILURE_RECIPIENTS", "")),
        )

    @property
    def configured(self) -> bool:
        return bool(self.host and self.sender)


class EmailNotifier:
    """
    Sends email over SMTP. When SMTP is not set up, or on a dry run, the email
    is saved as a text file in reports/outbox/ instead, so nothing is lost.
    """

    def __init__(self, settings: EmailSettings, dry_run: bool = False, outbox_dir: Path = OUTBOX_DIR):
        self.settings = settings
        self.dry_run = dry_run
        self.outbox_dir = Path(outbox_dir)

    def send(self, recipients: list[str], subject: str, body: str, attachments: list[Path] = ()) -> str:
        attachments = [Path(path) for path in attachments if Path(path).exists()]
        if self.dry_run or not self.settings.configured or not recipients:
            return self._save_to_outbox(recipients, subject, body, attachments)

        message = EmailMessage()
        message["Subject"] = subject
        message["From"] = self.settings.sender
        message["To"] = ", ".join(recipients)
        message.set_content(body)
        for path in attachments:
            subtype = "html" if path.suffix == ".html" else "markdown" if path.suffix == ".md" else "plain"
            message.add_attachment(path.read_text(encoding="utf-8"), subtype=subtype, filename=path.name)

        smtp_class = smtplib.SMTP_SSL if self.settings.port == 465 else smtplib.SMTP
        with smtp_class(self.settings.host, self.settings.port, timeout=60) as server:
            if self.settings.port == 587:
                server.starttls()
            if self.settings.username:
                server.login(self.settings.username, self.settings.password)
            server.send_message(message)
        return f"sent to {', '.join(recipients)}"

    def _save_to_outbox(self, recipients: list[str], subject: str, body: str, attachments: list[Path]) -> str:
        self.outbox_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(TIMEZONE).strftime("%Y-%m-%d_%H%M%S")
        kind = "failure" if subject.startswith("FAILED") else "summary"
        path = self.outbox_dir / f"{stamp}_{kind}.txt"
        header = (f"To: {', '.join(recipients) or '(no recipients set)'}\nSubject: {subject}\n"
                  f"Attachments: {', '.join(p.name for p in attachments) or 'none'}\n\n")
        path.write_text(header + body, encoding="utf-8")
        return f"saved to {path}"


# Run results and email text

@dataclass
class CycleResult:
    run_date: str
    company_results: list[CompanyResult]
    new_jobs: list
    removed_jobs: list
    report: object = None
    claude_note: str = ""
    cost_report: dict = field(default_factory=dict)
    repeated_failures: dict[str, int] = field(default_factory=dict)  # company_id -> failed runs in a row

    @property
    def failed_companies(self) -> list[CompanyResult]:
        return [result for result in self.company_results if not result.ok]

    @property
    def status(self) -> str:
        if self.company_results and len(self.failed_companies) == len(self.company_results):
            return "failed"
        return "partial" if self.failed_companies else "ok"


def _posting_line(job) -> str:
    location = f" ({job.location})" if job.location else ""
    return f"- {job.company_name} - {job.title or 'Untitled posting'}{location}\n  {job.job_url}"


def _posting_list(jobs: list) -> list[str]:
    lines = [_posting_line(job) for job in jobs[:MAX_LISTED_POSTINGS]] or ["- None this week"]
    if len(jobs) > MAX_LISTED_POSTINGS:
        lines.append(f"- ...and {len(jobs) - MAX_LISTED_POSTINGS} more (see the attached report)")
    return lines


def budget_lines(cost_report: dict) -> list[str]:
    """Monthly Claude spending, with a warning when it is close to or at the cap."""
    spent = cost_report.get("month_cost_usd", 0.0)
    budget = cost_report.get("monthly_budget_usd", 0.0) or 0.0
    share = f" ({spent / budget:.0%})" if budget else ""
    lines = [f"- Spending this month: ${spent:.2f} of ${budget:.2f}{share}, "
             f"{cost_report.get('month_calls', 0)} posting check(s)."]
    status = cost_report.get("budget_status")
    if status == "near_cap":
        lines.append("- WARNING: spending is close to the monthly cap. Claude checks will stop when it is "
                     "reached; reply if the cap should be raised.")
    elif status == "reached":
        lines.append("- The monthly cap has been reached. Claude checks are paused until next month.")
    return lines


def _display_date(run_date: str) -> str:
    return datetime.fromisoformat(run_date).strftime("%A, %B %d, %Y").replace(" 0", " ")


def build_summary_email(cycle: CycleResult) -> tuple[str, str]:
    report = cycle.report
    open_postings = report.salary_analysis.get("jobs_total", 0) if report else 0
    companies_hiring = getattr(report, "companies_hiring", 0) if report else 0
    flagged_jobs = len(report.job_review_flags) if report else 0
    flagged_companies = len(report.review_flags) if report else 0

    subject = (f"Drone job board weekly update - {cycle.run_date}: "
               f"{len(cycle.new_jobs)} new, {len(cycle.removed_jobs)} removed")
    lines = [
        f"Drone job board - weekly update for {_display_date(cycle.run_date)}",
        "",
        "Summary",
        f"- {len(cycle.new_jobs)} new posting(s), {len(cycle.removed_jobs)} posting(s) removed by employers",
        f"- {open_postings} open postings from {companies_hiring} companies",
        f"- {flagged_jobs} job(s) and {flagged_companies} company(ies) flagged for review (list attached)",
        "",
        f"New postings ({len(cycle.new_jobs)})",
        *_posting_list(cycle.new_jobs),
        "",
        f"Removed postings ({len(cycle.removed_jobs)})",
        *_posting_list(cycle.removed_jobs),
        "",
        "Claude checks",
        f"- {cycle.claude_note}",
        *budget_lines(cycle.cost_report),
    ]

    failed = cycle.failed_companies
    if failed:
        lines += ["", f"Companies that could not be reached this week ({len(failed)})"]
        for result in failed:
            line = f"- {result.name}: {result.error}"
            runs = cycle.repeated_failures.get(result.company_id, 0)
            if runs >= REPEATED_FAILURE_RUNS:
                line += (f". Failed {runs} weeks in a row; please decide whether to keep it on the list "
                         f"(see reports/proposed_companies.md for replacements).")
            lines.append(line)

    lines += ["", f"Attached: {', '.join(ATTACHMENTS)}"]
    return subject, "\n".join(lines) + "\n"


def build_failure_email(run_date: str, error: str, next_run: datetime | None = None) -> tuple[str, str]:
    subject = f"FAILED: drone job board weekly run - {run_date}"
    lines = [
        f"The weekly run on {_display_date(run_date)} did not finish, so no summary email was sent.",
        "",
        "What went wrong:",
        error.strip(),
    ]
    if next_run:
        lines += ["", f"The next scheduled run is {next_run.strftime('%A, %B %d at %I:%M %p %Z')}. "
                      "The run can also be started by hand once the problem is fixed (see README)."]
    return subject, "\n".join(lines) + "\n"


def claude_setting(env=None, sample_file: Path | None = None) -> tuple[bool, str]:
    """
    Claude runs on the weekly cycle only when CLAUDE_ENABLED is set and the
    sample review has been approved (every posting marked, 90% or more correct).
    """
    env = os.environ if env is None else env
    if (env.get("CLAUDE_ENABLED") or "").strip().lower() not in ("1", "true", "yes"):
        return False, "Claude checks are off."
    sample = score_claude_sample(sample_file) if sample_file else score_claude_sample()
    if not sample["approved"]:
        return False, (f"Claude checks are waiting for the sample review: {sample['reviewed']} of "
                       f"{sample['total']} postings reviewed, {sample['accuracy']:.0%} correct "
                       f"(target {ACCURACY_TARGET:.0%}).")
    return True, "Claude checks are on for new and flagged postings."


def consecutive_failures(runs: list[dict], company_id: str) -> int:
    """How many of the most recent runs, in a row, could not read this company."""
    count = 0
    for run in reversed(runs):
        if run.get("status") == "error":
            continue  # a run that crashed says nothing about this company
        if company_id not in run.get("failed_companies", {}):
            break
        count += 1
    return count


# Scheduler

class Scheduler:
    def __init__(self, scrape_frequency: int = 7, next_run_time: datetime | None = None, is_active: bool = True,
                 csv_manager=None, notifier: EmailNotifier | None = None, history_file: Path = HISTORY_FILE,
                 env=None, only: list[str] | None = None, clock: Callable[[], datetime] | None = None):
        self.scrape_frequency = scrape_frequency  # days between runs
        self.is_active = is_active
        self.env = os.environ if env is None else env
        self.settings = EmailSettings.from_env(self.env)
        self.notifier = notifier or EmailNotifier(self.settings)
        self.csv_manager = csv_manager
        self.history_file = Path(history_file)
        self.only = only
        self._clock = clock or (lambda: datetime.now(TIMEZONE))
        self.next_run_time = next_run_time or self.get_next_run_time(self._clock())

    # Timing

    def get_next_run_time(self, after: datetime) -> datetime:
        """The first Monday at 8 a.m. (Toronto time) strictly after `after`."""
        local = after.astimezone(TIMEZONE)
        candidate = local.replace(hour=RUN_HOUR, minute=0, second=0, microsecond=0)
        candidate += timedelta(days=(RUN_WEEKDAY - candidate.weekday()) % 7)
        if candidate <= local:
            candidate += timedelta(days=self.scrape_frequency)
        return candidate

    def is_due(self, now: datetime | None = None) -> bool:
        """
        True on Monday from 8 a.m. Toronto time until a run has finished that
        day. A hosted service can call this hourly (or at both 12:00 and 13:00
        UTC to cover daylight saving time) and only one run happens.
        """
        local = (now or self._clock()).astimezone(TIMEZONE)
        if local.weekday() != RUN_WEEKDAY or local.hour < RUN_HOUR:
            return False
        today = local.date().isoformat()
        return not any(run.get("date") == today and run.get("status") in ("ok", "partial")
                       for run in self._load_history())

    def schedule_scraping_cycle(self) -> None:
        """Keeps running: waits for each Monday at 8 a.m. and runs the cycle."""
        print(f"Scheduler started. Next run: {self.next_run_time:%A %Y-%m-%d %H:%M %Z}.")
        while self.is_active:
            wait = (self.next_run_time - self._clock()).total_seconds()
            if wait > 0:
                time.sleep(min(wait, 3600))  # wake up hourly so clock changes are picked up
                continue
            if self.is_due():
                self.run_cycle()
            self.next_run_time = self.get_next_run_time(self._clock())
            print(f"Next run: {self.next_run_time:%A %Y-%m-%d %H:%M %Z}.")

    # Steps of the cycle

    def trigger_scraping(self, claude: ClaudeCheck) -> tuple[list[CompanyResult], list, list]:
        results = scrape(self.csv_manager, claude, only=self.only)
        new_jobs = [job for result in results for job in result.new_jobs]
        removed_jobs = mark_removed_jobs(self.csv_manager, results, today=self._today())
        return results, new_jobs, removed_jobs

    def trigger_analytics(self):
        return generate_report(self.csv_manager)

    def send_completion_notification(self, cycle: CycleResult) -> str:
        subject, body = build_summary_email(cycle)
        # Latest summary is also kept as a file, so it can be read without the email.
        REPORTS_DIR.mkdir(exist_ok=True)
        (REPORTS_DIR / "weekly_summary.txt").write_text(f"{subject}\n\n{body}", encoding="utf-8")
        return self.notifier.send(self.settings.summary_recipients, subject, body,
                                  [REPORTS_DIR / name for name in ATTACHMENTS])

    def send_failure_notification(self, error: str) -> str:
        subject, body = build_failure_email(self._today(), error, self.get_next_run_time(self._clock()))
        return self.notifier.send(self.settings.failure_recipients, subject, body)

    def run_cycle(self) -> CycleResult | None:
        """
        Runs one weekly cycle and sends the right email. Returns the result,
        or None when the run crashed (the failure email has been sent).
        """
        started = self._clock()
        print(f"Weekly run started {started:%Y-%m-%d %H:%M %Z}.")
        try:
            self.csv_manager = self.csv_manager or build_csv_manager()
            use_claude, claude_note = claude_setting(self.env)
            client = ClaudeAPIClient(usage_file=str(USAGE_FILE))
            claude = ClaudeCheck(client if use_claude else None)

            results, new_jobs, removed_jobs = self.trigger_scraping(claude)
            report = self.trigger_analytics()
            cycle = CycleResult(self._today(), results, new_jobs, removed_jobs, report, claude_note,
                                client.get_cost_report())
        except Exception:
            error = traceback.format_exc()
            print(error)
            self._record_run({"date": self._today(), "status": "error", "error": error.strip().splitlines()[-1]})
            print("Failure email " + self.send_failure_notification(error))
            return None

        history = self._record_run({
            "date": cycle.run_date,
            "started": started.isoformat(timespec="seconds"),
            "finished": self._clock().isoformat(timespec="seconds"),
            "status": cycle.status,
            "new_jobs": len(cycle.new_jobs),
            "removed_jobs": len(cycle.removed_jobs),
            "failed_companies": {result.company_id: result.error for result in cycle.failed_companies},
            "claude_month_cost_usd": cycle.cost_report.get("month_cost_usd", 0.0),
        })
        cycle.repeated_failures = {result.company_id: consecutive_failures(history, result.company_id)
                                   for result in cycle.failed_companies}

        if cycle.status == "failed":
            reasons = "\n".join(f"- {result.name}: {result.error}" for result in cycle.failed_companies)
            print("Failure email " + self.send_failure_notification(
                "None of the company career sites could be read. This usually means the server lost its "
                f"internet connection or the scraper is being blocked.\n\n{reasons}"))
        else:
            print("Summary email " + self.send_completion_notification(cycle))
        return cycle

    # Helpers

    def _today(self) -> str:
        return self._clock().astimezone(TIMEZONE).date().isoformat()

    def _load_history(self) -> list[dict]:
        try:
            return json.loads(self.history_file.read_text(encoding="utf-8")).get("runs", [])
        except (FileNotFoundError, ValueError):
            return []

    def _record_run(self, run: dict) -> list[dict]:
        runs = (self._load_history() + [run])[-HISTORY_RUNS_KEPT:]
        self.history_file.write_text(json.dumps({"runs": runs}, indent=2), encoding="utf-8")
        return runs


def main() -> None:
    arg_parser = argparse.ArgumentParser(description="Weekly scrape, report and summary email.")
    arg_parser.add_argument("--once", action="store_true", help="run one cycle now instead of waiting for Monday")
    arg_parser.add_argument("--if-due", action="store_true",
                            help="with --once: only run if it is Monday 8 a.m. or later and no run finished today")
    arg_parser.add_argument("--dry-run", action="store_true",
                            help="save the emails to reports/outbox/ instead of sending them")
    arg_parser.add_argument("--companies", nargs="+", metavar="COMPANY_ID",
                            help="only scrape these company_ids (for testing)")
    args = arg_parser.parse_args()

    settings = EmailSettings.from_env()
    scheduler = Scheduler(notifier=EmailNotifier(settings, dry_run=args.dry_run), only=args.companies)

    if not args.once:
        scheduler.schedule_scraping_cycle()
        return
    if args.if_due and not scheduler.is_due():
        print("Not due: the weekly run happens Mondays from 8 a.m. Toronto time and has already run "
              "today, or it is not Monday yet.")
        return
    cycle = scheduler.run_cycle()
    sys.exit(0 if cycle and cycle.status != "failed" else 1)


if __name__ == "__main__":
    main()
