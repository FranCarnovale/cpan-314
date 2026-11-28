import hashlib
import re
from datetime import date
from typing import List, Tuple

from models import Job


class JobParser:
    """
    Parses raw scraped job data into Job model objects.

    Extracts structured fields (skills, location, salary, etc.)
    from unstructured job posting text using regex heuristics.
    """

    # Checked against the job title first: the title is the reliable signal.
    EXPERIENCE_PATTERNS = [
        (r"\b(intern|internship|co-?op)\b", "Intern"),
        (r"\b(entry.?level|junior|jr\.?)\b", "Junior"),
        (r"\b(mid.?level|intermediate)\b", "Mid"),
        (r"\b(senior|sr\.?)\b", "Senior"),
        (r"\b(lead|principal|staff)\b", "Lead"),
        (r"\b(director|vp|vice.?president)\b", "Director"),
    ]

    # Used on the body text only when the title says nothing. Bare words such as
    # "lead" or "intern" are left out: they appear in almost every posting body
    # ("lead the team", "internal") and would mislabel the role.
    EXPERIENCE_TEXT_PATTERNS = [
        (r"\b(?:this|an?|summer|fall|winter|spring|\d+.month) (?:internship|co-?op)\b", "Intern"),
        (r"\bentry.?level\b", "Junior"),
        (r"\bmid.?level\b", "Mid"),
        (r"\bsenior.?level\b", "Senior"),
    ]

    EMPLOYMENT_PATTERNS = [
        (r"\b(full.?time|permanent)\b", "Full-time"),
        (r"\b(part.?time)\b", "Part-time"),
        (r"\b(contract|contractor|freelance)\b", "Contract"),
        (r"\b(intern|internship|co-?op)\b", "Internship"),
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

    # Skills whose names are also ordinary English words. These are matched
    # case-sensitively and only where they read as a technology, so "go to
    # market" or "rust prevention" do not count as programming languages.
    SKILL_OVERRIDES = {
        "Go": r"\bGolang\b|\bGo(?=\s*[,/)]|\s+(?:and|or)\s+[A-Z])|(?:(?<=, )|(?<=/)|(?<=\())Go\b",
        "Rust": r"\bRust\b(?!\s+(?:prevention|protection|proof))",
    }

    # (pattern, canonical label, group). Within a group only the first matching
    # rule counts, so "Transport Canada Basic RPAS" yields one label, not two.
    #
    # A wrong certification is worse than a blank one, so labels only claim what
    # the text states: "RPAS" on its own is just the Canadian word for a drone
    # and is not treated as a certification, and "FAA" without "Part 107" is
    # recorded as unspecified rather than assumed to be Part 107.
    CERT_RULES = [
        (r"Advanced(?: Operations)?\W+RPAS|RPAS\b[^.]{0,40}\bAdvanced Operations|Transport Canada Advanced RPAS",
         "Transport Canada Advanced RPAS", "transport_canada"),
        (r"Basic(?: Operations)?\W+RPAS|RPAS\b[^.]{0,40}\bBasic Operations|Transport Canada Basic RPAS",
         "Transport Canada Basic RPAS", "transport_canada"),
        # Aircraft Maintenance Engineer licence: a named Transport Canada licence
        # for crewed aircraft, not a drone certificate.
        (r"\bAME\b[^.]{0,15}\blicen[cs]\w*|Transport Canada\W+(?:M1|M2|E|S|M)?\W*AME\b",
         "Transport Canada AME Licence", "ame"),
        # "Transport Canada" alone (for example "Transport Canada regulations")
        # is not a certification; it needs certificate or licence wording nearby.
        (r"(?:Transport Canada|\bTCCA\b|\bRPAS\b)[^.]{0,30}\b(?:certificat|licen[cs])|"
         r"\b(?:certificat\w*|licen[cs]\w*)[^.]{0,25}\b(?:RPAS|Transport Canada)\b",
         "Transport Canada RPAS (unspecified)", "transport_canada"),
        (r"Part\s*107|Remote Pilot Certificate|Remote Pilot Licen[cs]e", "FAA Part 107", "faa"),
        (r"\bFAA\b", "FAA (unspecified)", "faa"),
        # A drone licence asked for without saying which one. Only used when no
        # Transport Canada or FAA rule matched, so a named licence always wins.
        (r"\b(?:drone|UAV|UAS|sUAS)\s+(?:pilot\s+)?(?:licen[cs]\w*|certificat\w*)|"
         r"\bpilot\s+(?:licen[cs]\w*|certificat\w*)[^.]{0,30}\b(?:drone|UAV|UAS)s?\b",
         "Drone pilot licence (unspecified)", "drone_licence"),
        (r"P\.\s?Eng\b\.?|Professional Engineer\b", "P.Eng.", "peng"),
        (r"\bPMP\b", "PMP", "pmp"),
        (r"AWS Certified", "AWS Certified", "aws"),
        (r"Azure Certified", "Azure Certified", "azure"),
        (r"\bISO\s?(\d{4,5})\b", "ISO {}", "iso"),
        (r"Six Sigma", "Six Sigma", "six_sigma"),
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

    # "remote" is everyday drone vocabulary ("remote pilot", "remote sensing").
    # These phrases are removed before looking for remote-work wording.
    REMOTE_NOISE = (
        r"remote(?:ly)?[\s-]+(?:pilot\w*|sensing|control\w*|id\b|operat\w+|aircraft|"
        r"site\w*|area\w*|location\w*|communit\w+|monitor\w+|inspection\w*|region\w*|"
        r"environment\w*|access)"
    )

    # A dollar figure only counts as a salary when salary wording is nearby and
    # the amount is a plausible yearly figure. Anything else ("$230M raised",
    # "$2,750 per year" in benefits, hourly rates) is left blank, never guessed.
    SALARY_CONTEXT = (
        r"salary|salaries|compensation|pay range|base pay|pay scale|wage|"
        r"per year|per annum|annual|a year|/\s?(?:yr|year)|\bOTE\b"
    )
    MIN_ANNUAL_SALARY = 10_000
    MAX_ANNUAL_SALARY = 1_000_000

    def parse(self, scraped: dict, company) -> Job:
        """
        Converts a scraped job dict + Company into a Job model object.

        scraped keys expected: job_url, title, job_text, platform
        optional: post_date, location (taken as-is when the page states them)
        """
        text = scraped.get("job_text", "")
        title = scraped.get("title", "")
        job_url = scraped.get("job_url", "")

        salary_min, salary_max = self._extract_salary(text)

        job = Job(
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
            location=scraped.get("location") or self._extract_location(text),
            employment_type=scraped.get("employment_type") or self._extract_employment_type(text),
            post_date=scraped.get("post_date", ""),
            scraped_date=date.today().isoformat(),
        )
        job.set_review(review_reasons(job))
        return job

    def _generate_job_id(self, company_id: str, job_url: str) -> str:
        hash_val = hashlib.md5(job_url.encode()).hexdigest()[:8]
        return f"{company_id}_{hash_val}"

    def _extract_location(self, text: str) -> str:
        work_text = re.sub(self.REMOTE_NOISE, " ", text, flags=re.IGNORECASE)
        is_remote = bool(re.search(r"\bremote\b", work_text, re.IGNORECASE))
        is_hybrid = bool(re.search(r"\bhybrid\b(?![\s-]+(?:vtol|drone|aircraft|propulsion|electric|power|system|engine|vehicle|uav))",
                                   work_text, re.IGNORECASE))

        if is_remote and is_hybrid:
            return "Remote / Hybrid"
        if is_remote:
            return "Remote"
        if is_hybrid:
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
        for pattern, label in self.EXPERIENCE_PATTERNS:
            if re.search(pattern, title, re.IGNORECASE):
                return label
        for pattern, label in self.EXPERIENCE_TEXT_PATTERNS:
            if re.search(pattern, text, re.IGNORECASE):
                return label
        return ""

    def _extract_salary(self, text: str) -> Tuple[float, float]:
        """
        Returns (min, max) yearly salary stated in the posting, or (0.0, 0.0)
        when no salary is clearly stated.
        """
        amount = r"(\d[\d,]*(?:\.\d+)?)\s*(k\b)?"
        pattern = rf"\$\s*{amount}(?:\s*(?:-|–|—|to)\s*\$?\s*{amount})?"

        for match in re.finditer(pattern, text, re.IGNORECASE):
            window = text[max(0, match.start() - 120): match.end() + 60]
            if not re.search(self.SALARY_CONTEXT, window, re.IGNORECASE):
                continue

            low = float(match.group(1).replace(",", ""))
            low_is_k = bool(match.group(2))
            if match.group(3):
                high = float(match.group(3).replace(",", ""))
                high_is_k = bool(match.group(4))
                # "$80 - $100k": the k applies to both ends.
                low_is_k = low_is_k or (high_is_k and low < 1000)
            else:
                high, high_is_k = low, low_is_k

            if low_is_k:
                low *= 1000
            if high_is_k:
                high *= 1000

            if not (self.MIN_ANNUAL_SALARY <= low <= high <= self.MAX_ANNUAL_SALARY):
                continue
            return low, high

        return 0.0, 0.0

    def _extract_skills(self, text: str) -> List[str]:
        found = []
        for skill in self.SKILLS:
            override = self.SKILL_OVERRIDES.get(skill)
            if override:
                matched = re.search(override, text)
            else:
                # \b fails next to "+" and "#", so "C++," was never matched.
                # Explicit boundaries handle C++, C# and Node.js correctly.
                matched = re.search(rf"(?<![\w+#]){re.escape(skill)}(?![\w+#])", text, re.IGNORECASE)
            if matched:
                found.append(skill)
        return found

    def _extract_certifications(self, text: str) -> List[str]:
        return canonicalize_certifications(text)


def canonicalize_certifications(text: str) -> List[str]:
    """
    Returns canonical certification labels found in text, one per label.
    Used for new postings and to clean certifications already stored in jobs.csv.
    """
    found: List[str] = []
    used_groups = set()
    for pattern, label, group in JobParser.CERT_RULES:
        if group in used_groups:
            continue
        if group == "drone_licence" and used_groups & {"transport_canada", "faa"}:
            continue
        match = re.search(pattern, text or "", re.IGNORECASE)
        if not match:
            continue
        used_groups.add(group)
        if "{}" in label:
            label = label.format(match.group(1))
        if label not in found:
            found.append(label)
    return found


UNSPECIFIED_MARK = "(unspecified)"

# Words that show a posting is about drones. Used to keep only drone roles from
# large employers (utilities) whose job boards are mostly unrelated work.
DRONE_KEYWORDS = re.compile(
    r"\b(?:drones?|RPAS|UAVs?|UAS|sUAS|unmanned aerial|uncrewed aerial|remotely piloted)\b",
    re.IGNORECASE,
)


def is_drone_related(*texts: str) -> bool:
    return any(DRONE_KEYWORDS.search(text or "") for text in texts)


def review_reasons(job: Job) -> List[str]:
    """
    Reasons a person should check this job before it is trusted. A
    certification that is asked for but not named exactly is flagged rather
    than guessed or dropped.
    """
    reasons = []
    unclear = [cert for cert in job.extract_certifications() if UNSPECIFIED_MARK in cert]
    if unclear:
        reasons.append("certification not named exactly: " + ", ".join(unclear))
    return reasons
