from urllib.parse import urlparse
import requests

class Company:
    SEGMENTS = ("Commercial", "Defense", "Dual use", "Other")

    def __init__(self, company_id: str, name: str, website: str, industry_highlevel: str, industry_subcategory: str,
                 category: str, location: str, date_added: str, last_validated: str,
                 drone_segment: str = "Other", needs_review: str | bool = True):
        self.company_id = company_id
        self.name = name
        self.website = website
        self.industry_highlevel = industry_highlevel
        self.industry_subcategory = industry_subcategory
        self.category = category
        self.location = location
        self.date_added = date_added
        self.last_validated = last_validated
        # Unknown or blank segments fall back to "Other" so they show up for review.
        self.drone_segment = drone_segment if drone_segment in self.SEGMENTS else "Other"
        self.needs_review = str(needs_review).strip().lower() in ("true", "1", "yes")

        self.REQUIRED_COMPANY_FIELDS = [
            "company_id",
            "name",
            "website",
        ]
    
    def validate_url(self) -> bool:
        if not self.website or not self.website.strip():
            return False
        parsed = urlparse(self.website.strip())
        return bool(parsed.scheme and parsed.netloc)

    def get_careers_page(self) -> str:
        if not self.validate_url():
            return ""
        base = self.website.rstrip("/")
        common_paths = [
            "/careers",
            "/jobs",
            "/about/careers",
            "/company/careers",
            "/join-us",
            "/work-with-us",
        ]
        for path in common_paths:
            url = base + path
            try:
                response = requests.head(url, timeout=5)
                if response.status_code == 200:
                    return url
                response = requests.get(url, timeout=5)
                if response.status_code == 200:
                    return url
            except requests.RequestException:
                continue
        return ""

    def to_csv_row(self) -> dict[str, str]:
        return {
            "company_id": self.company_id,
            "name": self.name,
            "website": self.website,
            "industry_highlevel": self.industry_highlevel,
            "industry_subcategory": self.industry_subcategory,
            "category": self.category,
            "location": self.location,
            "date_added": self.date_added,
            "last_validated": self.last_validated,
            "drone_segment": self.drone_segment,
            "needs_review": str(self.needs_review),
        }