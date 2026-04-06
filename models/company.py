


class Company:
    def __init__(self, company_id: str, name: str, website: str, industry_highlevel: str, industry_subcategory: str,
                 category: str, location: str, date_added: str, last_validated: str):
        self.company_id = company_id
        self.name = name
        self.website = website
        self.industry_highlevel = industry_highlevel
        self.industry_subcategory = industry_subcategory
        self.category = category
        self.location = location
        self.date_added = date_added
        self.last_validated = last_validated

        self.REQUIRED_COMPANY_FIELDS = [
            "company_id",
            "name",
            "website",
        ]
    
    def validate_url() -> bool:
        pass

    def get_careers_page() -> str:
        pass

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
        }