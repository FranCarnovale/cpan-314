import datetime

class Report:
    def __init__(self, report_type: str, date_generated: datetime.date, top_skills: dict, top_certifications: dict, 
                 salary_analysis: dict, industry_breakdown: dict, regional_breakdown: dict):
        self.report_type = report_type
        self.date_generated = date_generated
        self.top_skills = top_skills or {}
        self.top_certifications = top_certifications or {}
        self.salary_analysis = salary_analysis or {}
        self.industry_breakdown = industry_breakdown or {}
        self.regional_breakdown = regional_breakdown or {}

    def to_markdown(self) -> str:
        md = f"# {self.report_type} Report - {self.date_generated}\n\n"
        md += "## Top Skills\n"
        for skill, count in self.top_skills.items():
            md += f"- {skill}: {count}\n"
        md += "\n## Top Certifications\n"
        for cert, count in self.top_certifications.items():
            md += f"- {cert}: {count}\n"
        md += "\n## Salary Analysis\n"
        for key, value in self.salary_analysis.items():
            md += f"- {key}: {value}\n"
        md += "\n## Industry Breakdown\n"
        for industry, count in self.industry_breakdown.items():
            md += f"- {industry}: {count}\n"
        md += "\n## Regional Breakdown\n"
        for region, count in self.regional_breakdown.items():
            md += f"- {region}: {count}\n"
        return md
    
    def to_html(self) -> str:
        return """
        <html>
        <head>
            <title>{report_type} Report - {date_generated}</title>
        </head>
        <body>
            <h1>{report_type} Report - {date_generated}</h1>
            <h2>Top Skills</h2>
            <ul>
                {skills_list}
            </ul>
            <h2>Top Certifications</h2>
            <ul>
                {certifications_list}
            </ul>
            <h2>Salary Analysis</h2>
            <ul>
                {salary_list}
            </ul>
            <h2>Industry Breakdown</h2>
            <ul>
                {industry_list}
            </ul>
            <h2>Regional Breakdown</h2>
            <ul>
                {regional_list}
            </ul>
        </body>    
        </html>"""
    
    def export_visualization(self):
        pass