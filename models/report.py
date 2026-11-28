from __future__ import annotations

from datetime import date
from html import escape
from pathlib import Path
import matplotlib
matplotlib.use("Agg")  # charts are only saved to files, so no display is needed
import matplotlib.pyplot as plt

class Report:
    def __init__(self, report_type: str, date_generated: date, top_skills: dict, top_certifications: dict,
                 salary_analysis: dict, industry_breakdown: dict, regional_breakdown: dict,
                 segment_breakdown: dict | None = None, posting_freshness: dict | None = None,
                 review_flags: dict | None = None, job_review_flags: list[dict] | None = None):
        self.report_type = report_type
        self.date_generated = date_generated
        self.top_skills = top_skills or {}
        self.top_certifications = top_certifications or {}
        self.salary_analysis = salary_analysis or {}
        self.industry_breakdown = industry_breakdown or {}
        self.regional_breakdown = regional_breakdown or {}
        self.segment_breakdown = segment_breakdown or {}
        self.posting_freshness = posting_freshness or {}
        self.review_flags = review_flags or {}
        self.job_review_flags = job_review_flags or []

    # Short explanations printed under a section heading.
    SECTION_NOTES = {
        "Posting Freshness": "\"First seen\" is the date our scraper first found a posting. It is not the date "
                             "the employer posted it; that is only known when the posting page states it.",
        "Companies Flagged for Review": "Companies whose drone segment is unclear (tagged Other or Dual use) "
                                        "or that are missing from companies.csv.",
        "Jobs Flagged for Review": "Postings a person should check before they are trusted, for example a "
                                   "certification that is asked for but not named exactly.",
    }

    def _job_flag_items(self) -> dict:
        return {f"{flag['company']} - {flag['title']}": f"{flag['reason']} ({flag['url']})"
                for flag in self.job_review_flags}

    def review_list_markdown(self) -> str:
        """
        Stand-alone short list of companies and jobs to review, meant to be
        attached to or pasted into the weekly summary email.
        """
        md = f"# Flagged for Review - {self.date_generated}\n\n"
        md += f"## Companies ({len(self.review_flags)})\n"
        md += "".join(f"- {name}: {detail}\n" for name, detail in self.review_flags.items()) or "- None\n"
        md += f"\n## Jobs ({len(self.job_review_flags)})\n"
        md += "".join(f"- {flag['company']} - [{flag['title']}]({flag['url']}): {flag['reason']}\n"
                      for flag in self.job_review_flags) or "- None\n"
        return md

    def _sections(self) -> list[tuple[str, dict]]:
        return [
            ("Top Skills", self.top_skills),
            ("Top Certifications", self.top_certifications),
            ("Salary Analysis", self.salary_analysis),
            ("Drone Segment Breakdown", self.segment_breakdown),
            ("Industry Breakdown", self.industry_breakdown),
            ("Regional Breakdown", self.regional_breakdown),
            ("Posting Freshness", self.posting_freshness),
            ("Companies Flagged for Review", self.review_flags),
            ("Jobs Flagged for Review", self._job_flag_items()),
        ]

    def to_markdown(self) -> str:
        md = f"# {self.report_type} Report - {self.date_generated}\n\n"
        for title, data in self._sections():
            md += f"## {title}\n"
            if title in self.SECTION_NOTES:
                md += f"_{self.SECTION_NOTES[title]}_\n\n"
            for key, value in data.items():
                md += f"- {key}: {value}\n"
            md += "\n"
        return md

    def to_html(self) -> str:
        sections = ""
        for title, data in self._sections():
            items = "".join(f"<li>{escape(str(key))}: {escape(str(value))}</li>" for key, value in data.items())
            note = f"<p><em>{escape(self.SECTION_NOTES[title])}</em></p>\n" if title in self.SECTION_NOTES else ""
            sections += f"<h2>{escape(title)}</h2>\n{note}<ul>\n{items}\n</ul>\n"
        return f"""<html>
<head>
    <title>{escape(self.report_type)} Report - {self.date_generated}</title>
</head>
<body>
    <h1>{escape(self.report_type)} Report - {self.date_generated}</h1>
    {sections}</body>
</html>"""
    
    def export_visualizations(self, output_dir: str = "reports/visualizations") -> list[Path]:
        output_path = Path(output_dir)
        output_path.mkdir(parents=True, exist_ok=True)

        saved_files = []

        if self.top_skills:
            file_path = output_path / "top_skills.png"
            self._save_bar_chart(
                data=self.top_skills,
                title="Top Skills",
                xlabel="Skill",
                ylabel="Count",
                file_path=file_path,
            )
            saved_files.append(file_path)

        if self.top_certifications:
            file_path = output_path / "top_certifications.png"
            self._save_bar_chart(
                data=self.top_certifications,
                title="Top Certifications",
                xlabel="Certification",
                ylabel="Count",
                file_path=file_path,
            )
            saved_files.append(file_path)

        if self.segment_breakdown and any(self.segment_breakdown.values()):
            file_path = output_path / "segment_breakdown.png"
            self._save_pie_chart(
                data={k: v for k, v in self.segment_breakdown.items() if v},
                title="Drone Segment Breakdown",
                file_path=file_path,
            )
            saved_files.append(file_path)

        if self.industry_breakdown:
            file_path = output_path / "industry_breakdown.png"
            self._save_pie_chart(
                data=self.industry_breakdown,
                title="Industry Breakdown",
                file_path=file_path,
            )
            saved_files.append(file_path)

        if self.regional_breakdown:
            file_path = output_path / "regional_breakdown.png"
            self._save_bar_chart(
                data=self.regional_breakdown,
                title="Regional Breakdown",
                xlabel="Region",
                ylabel="Count",
                file_path=file_path,
            )
            saved_files.append(file_path)

        return saved_files

    def _save_bar_chart(self, data: dict, title: str, xlabel: str, ylabel: str, file_path: Path) -> None:
        labels = list(data.keys())
        values = list(data.values())

        plt.figure(figsize=(10, 6))
        plt.bar(labels, values)
        plt.title(title)
        plt.xlabel(xlabel)
        plt.ylabel(ylabel)
        plt.xticks(rotation=45, ha="right")
        plt.tight_layout()
        plt.savefig(file_path)
        plt.close()

    def _save_pie_chart(self, data: dict, title: str, file_path: Path) -> None:
        labels = list(data.keys())
        values = list(data.values())

        plt.figure(figsize=(8, 8))
        plt.pie(values, labels=labels, autopct="%1.1f%%")
        plt.title(title)
        plt.tight_layout()
        plt.savefig(file_path)
        plt.close()