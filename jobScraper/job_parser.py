import hashlib
import re
from datetime import date
from typing import List, Optional, Tuple

from models import Job


class JobParser:
    """
    Parses raw scraped job data into Job model objects.

    Extracts structured fields (skills, location, salary, etc.)
    from unstructured job posting text using regex heuristics.
    """

    EXPERIENCE_PATTERNS = [
        (r"\b(intern|internship|co.?op)\b", "Intern"),
        (r"\b(entry.?level|junior|jr\.?)\b", "Junior"),
        (r"\b(mid.?level|intermediate)\b", "Mid"),
        (r"\b(senior|sr\.?)\b", "Senior"),
        (r"\b(lead|principal|staff)\b", "Lead"),
        (r"\b(director|vp|vice.?president)\b", "Director"),
    ]

    EMPLOYMENT_PATTERNS = [
        (r"\b(full.?time|permanent)\b", "Full-time"),
        (r"\b(part.?time)\b", "Part-time"),
        (r"\b(contract|contractor|freelance)\b", "Contract"),
        (r"\b(intern|internship|co.?op)\b", "Internship"),
    ]

    SKILLS = [
        "Python", "C++", "C#", "Java", "Go", "Rust",
        "ROS", "ROS2", "MAVLink", "ArduPilot", "PX4",
        "MATLAB", "Simulink",
        "GPS", "GNSS", "LiDAR", "Radar", "IMU",
        "Computer Vision", "OpenCV", "SLAM",
        "Machine Learning", "Deep Learning", "TensorFlow", "PyTorch",
        "Embedded Systems", "FPGA", "RTOS", "Linux",
        "RF", "Radio Frequency", "Antenna", "PCB",
        "SolidWorks", "Fusion 360", "AutoCAD", "CAD",
        "Flight Planning", "UAV Operations",
        "GIS", "Photogrammetry", "Mapping",
        "AWS", "Azure", "GCP", "Docker", "Kubernetes",
        "React", "TypeScript", "JavaScript", "Node.js",
        "SQL", "PostgreSQL", "MongoDB",
        "Git", "Agile", "Scrum",
    ]

    CERT_PATTERNS = [
        r"Transport Canada",
        r"Advanced RPAS",
        r"Basic RPAS",
        r"\bRPAS\b",
        r"Part 107",
        r"\bFAA\b",
        r"P\.Eng\.?",
        r"Professional Engineer",
        r"PMP",
        r"AWS Certified[\w\s]*",
        r"Azure Certified[\w\s]*",
        r"ISO \d+",
        r"Six Sigma",
    ]

    CANADIAN_CITIES = [
        "Vancouver", "Toronto", "Calgary", "Edmonton", "Ottawa",
        "Montreal", "Waterloo", "Kitchener", "Victoria", "Halifax",
        "Winnipeg", "Quebec City", "Kelowna", "Kamloops", "Saskatoon",
        "Regina", "Fredericton", "Whitehorse",
    ]

    US_CITIES = [
        "San Francisco", "New York", "Austin", "Seattle", "Boston",
        "San Diego", "Los Angeles", "Chicago", "Denver", "Atlanta",
        "Huntsville", "Arlington", "Reston", "San Jose",
    ]

    def parse(self, scraped: dict, company) -> Job:
        """
        Converts a scraped job dict + Company into a Job model object.

        scraped keys expected: job_url, title, job_text, platform
        """
        text = scraped.get("job_text", "")
        title = scraped.get("title", "")
        job_url = scraped.get("job_url", "")

        salary_min, salary_max = self._extract_salary(text)

        return Job(
            job_id=self._generate_job_id(company.company_id, job_url),
            company_id=company.company_id,
            company_name=company.name,
            company_website=company.website,
            job_url=job_url,
            title=title,
            skills_required=", ".join(self._extract_skills(text)),
            certifications_required=", ".join(self._extract_certifications(text)),
            experience_level=self._extract_experience_level(text, title),
            salary_min=salary_min,
            salary_max=salary_max,
            location=self._extract_location(text),
            employment_type=self._extract_employment_type(text),
            post_date="",
            scraped_date=date.today().isoformat(),
        )

    def _generate_job_id(self, company_id: str, job_url: str) -> str:
        hash_val = hashlib.md5(job_url.encode()).hexdigest()[:8]
        return f"{company_id}_{hash_val}"

    def _extract_location(self, text: str) -> str:
        if re.search(r"\bremote\b", text, re.IGNORECASE):
            if re.search(r"\bhybrid\b", text, re.IGNORECASE):
                return "Remote / Hybrid"
            return "Remote"

        if re.search(r"\bhybrid\b", text, re.IGNORECASE):
            return "Hybrid"

        for city in self.CANADIAN_CITIES + self.US_CITIES:
            if re.search(rf"\b{re.escape(city)}\b", text, re.IGNORECASE):
                return city

        return ""

    def _extract_employment_type(self, text: str) -> str:
        for pattern, label in self.EMPLOYMENT_PATTERNS:
            if re.search(pattern, text, re.IGNORECASE):
                return label
        return ""

    def _extract_experience_level(self, text: str, title: str) -> str:
        combined = f"{title} {text}"
        for pattern, label in self.EXPERIENCE_PATTERNS:
            if re.search(pattern, combined, re.IGNORECASE):
                return label
        return ""

    def _extract_salary(self, text: str) -> Tuple[float, float]:
        # Match ranges: $80,000 - $100,000 or $80k–$100k
        range_match = re.search(
            r"\$\s*([\d,]+\.?\d*)\s*(k)?\s*[-–to]+\s*\$\s*([\d,]+\.?\d*)\s*(k)?",
            text,
            re.IGNORECASE,
        )
        if range_match:
            min_val = float(range_match.group(1).replace(",", ""))
            max_val = float(range_match.group(3).replace(",", ""))
            if range_match.group(2):
                min_val *= 1000
            if range_match.group(4):
                max_val *= 1000
            return min_val, max_val

        # Match single value: $80,000 or $80k
        single_match = re.search(
            r"\$\s*([\d,]+\.?\d*)\s*(k)?",
            text,
            re.IGNORECASE,
        )
        if single_match:
            val = float(single_match.group(1).replace(",", ""))
            if single_match.group(2):
                val *= 1000
            return val, val

        return 0.0, 0.0

    def _extract_skills(self, text: str) -> List[str]:
        found = []
        for skill in self.SKILLS:
            if re.search(rf"\b{re.escape(skill)}\b", text, re.IGNORECASE):
                found.append(skill)
        return found

    def _extract_certifications(self, text: str) -> List[str]:
        found = []
        for pattern in self.CERT_PATTERNS:
            match = re.search(pattern, text, re.IGNORECASE)
            if match:
                found.append(match.group(0))
        return found
