"""
Sample review that must pass before Claude is turned on for the weekly runs.

Claude checks a sample of about 20 saved postings, mixed across drone pilot,
engineering and maintenance roles. Nothing is written to jobs.csv. The result
goes to reports/claude_sample_review.csv, where a reviewer marks each posting
correct (yes) or not (no). When every row is marked and at least 90% are
correct, the weekly run is allowed to use Claude.

Run from the project root:

    python -m clients.claude_sample_review --run      # needs the API key
    python -m clients.claude_sample_review --score    # after the reviewer has marked the file
"""
from __future__ import annotations

import argparse
import copy
import csv
import re
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.append(str(PROJECT_ROOT))

from models import Job

SAMPLE_SIZE = 20
ACCURACY_TARGET = 0.90
SAMPLE_FILE = PROJECT_ROOT / "reports" / "claude_sample_review.csv"

# Role groups asked for in the sample. A title is put in the first group that matches.
ROLE_GROUPS = [
    ("Drone pilot", re.compile(r"\b(pilot|operator|flight|instructor)\b", re.I)),
    ("Maintenance", re.compile(r"\b(technician|maintenance|mechanic|ame|repair|assembler|assembly)\b", re.I)),
    ("Engineering", re.compile(r"\b(engineer\w*|ing[ée]nieur\w*|developer|software|firmware|scientist)\b", re.I)),
]
OTHER_GROUP = "Other"

SAMPLE_HEADERS = [
    "job_id", "role_group", "company", "title", "url",
    "keyword_certifications", "claude_certifications",
    "keyword_experience", "claude_experience", "claude_salary", "claude_skills_added",
    "claude_flagged", "claude_review_reason",
    "reviewer_correct", "reviewer_notes",
]


def role_group(title: str) -> str:
    for name, pattern in ROLE_GROUPS:
        if pattern.search(title or ""):
            return name
    return OTHER_GROUP


def pick_sample(jobs: list[Job], size: int = SAMPLE_SIZE) -> list[Job]:
    """
    Picks postings in turn from the pilot, maintenance and engineering groups
    so the sample is mixed; other roles only fill places those groups cannot.
    Sorted by job_id first, so the same jobs.csv always gives the same sample.
    """
    groups: dict[str, list[Job]] = {name: [] for name, _ in ROLE_GROUPS}
    others: list[Job] = []
    for job in sorted((job for job in jobs if job.is_active), key=lambda job: job.job_id):
        groups.get(role_group(job.title), others).append(job)

    sample: list[Job] = []
    while len(sample) < size and any(groups.values()):
        for name in groups:
            if groups[name] and len(sample) < size:
                sample.append(groups[name].pop(0))
    return sample + others[:size - len(sample)]


def sample_row(original: Job, checked: Job) -> dict:
    """One CSV row comparing the keyword result with the result after Claude's check."""
    keyword_skills = {skill.lower() for skill in original.extract_skills()}
    added = [skill for skill in checked.extract_skills() if skill.lower() not in keyword_skills]
    salary = (f"{checked.salary_min:.0f}-{checked.salary_max:.0f}"
              if checked.salary_min and checked.salary_min != original.salary_min else "")
    return {
        "job_id": original.job_id,
        "role_group": role_group(original.title),
        "company": original.company_name,
        "title": original.title,
        "url": original.job_url,
        "keyword_certifications": original.certifications_required,
        "claude_certifications": checked.certifications_required,
        "keyword_experience": original.experience_level,
        "claude_experience": checked.experience_level,
        "claude_salary": salary,
        "claude_skills_added": ", ".join(added),
        "claude_flagged": str(checked.needs_review),
        "claude_review_reason": checked.review_reason,
        "reviewer_correct": "",
        "reviewer_notes": "",
    }


def run_sample(jobs: list[Job], fetch_text, check, output: Path = SAMPLE_FILE, size: int = SAMPLE_SIZE) -> int:
    """
    fetch_text(job) returns the posting text; check(job, text) runs Claude on
    the job in place and returns True when Claude answered. Only postings
    Claude really checked are written, so a missing key or package can never
    look like a passed review. Returns how many were checked; when that is
    zero the review file is left alone.
    """
    rows = []
    for job in pick_sample(jobs, size):
        text = fetch_text(job)
        if not text:
            print(f"  Skipped (page gone): {job.title}")
            continue
        checked = copy.deepcopy(job)
        if not check(checked, text):
            print(f"  Not checked by Claude: {job.title}")
            continue
        rows.append(sample_row(job, checked))
        print(f"  Checked: [{rows[-1]['role_group']}] {job.title}")

    if not rows:
        return 0

    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=SAMPLE_HEADERS)
        writer.writeheader()
        writer.writerows(rows)
    return len(rows)


def score(path: Path = SAMPLE_FILE) -> dict:
    """
    Reads the reviewer's marks. approved is True only when every posting is
    marked and the share marked correct reaches ACCURACY_TARGET.
    """
    try:
        with path.open(newline="", encoding="utf-8") as f:
            rows = list(csv.DictReader(f))
    except FileNotFoundError:
        rows = []
    marks = [(row.get("reviewer_correct") or "").strip().lower() for row in rows]
    reviewed = [mark for mark in marks if mark in ("yes", "no", "y", "n", "true", "false")]
    correct = sum(1 for mark in reviewed if mark in ("yes", "y", "true"))
    accuracy = correct / len(reviewed) if reviewed else 0.0
    return {
        "total": len(rows),
        "reviewed": len(reviewed),
        "correct": correct,
        "accuracy": round(accuracy, 3),
        "approved": bool(rows) and len(reviewed) == len(rows) and accuracy >= ACCURACY_TARGET,
    }


def main() -> None:
    arg_parser = argparse.ArgumentParser(description="Claude sample review before turning Claude on.")
    group = arg_parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--run", action="store_true", help=f"check {SAMPLE_SIZE} saved postings with Claude")
    group.add_argument("--score", action="store_true", help="read the reviewer's marks and report accuracy")
    args = arg_parser.parse_args()

    if args.score:
        result = score()
        print(f"{result['reviewed']} of {result['total']} postings reviewed, {result['correct']} correct "
              f"({result['accuracy']:.0%}). Target {ACCURACY_TARGET:.0%}: "
              + ("approved, Claude can be turned on." if result["approved"] else "not approved yet."))
        return

    from clients.claude_api_client import ClaudeAPIClient
    from jobScraper.job_scraper import JobScraper
    from jobScraper.run_job_scraper import ClaudeCheck, build_csv_manager

    scraper = JobScraper()
    claude = ClaudeCheck(ClaudeAPIClient(usage_file=str(PROJECT_ROOT / "claude_usage.json")))
    count = run_sample(build_csv_manager().read_jobs(),
                       fetch_text=lambda job: scraper.extract_job_text(job.job_url).get("job_text", ""),
                       check=claude.apply)
    if not count:
        sys.exit("\nClaude did not check any postings, so no review file was written. See the messages above; "
                 "usually the anthropic package is not installed or ANTHROPIC_API_KEY is not set.")
    print(f"\n{count} postings checked. Mark reviewer_correct (yes/no) in {SAMPLE_FILE}, "
          f"then run with --score.")


if __name__ == "__main__":
    main()
