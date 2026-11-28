"""
Canadian companies proposed to replace the inactive ones on the list.

These are NOT scraped and NOT in companies.csv. checkCandidates.py checks
which of them have a careers page the scraper can read and writes the
proposed list to reports/proposed_companies.md for the stakeholder. Once a
company is approved, move its entry into create_companies() and DRONE_SEGMENTS
in importCompanies.py and re-run the seed import.

The segment for each is a suggestion; the stakeholder confirms it.
"""
from models.company import Company
from seedCompanies.importCompanies import generate_company_id, get_current_date

# name, website, industry_highlevel, industry_subcategory, location, suggested segment
CANDIDATES = [
    ("Deep Trekker", "https://www.deeptrekker.com", "Drone Manufacturing", "Underwater Drones (ROVs)",
     "Kitchener, ON, Canada", "Commercial"),
    ("Kongsberg Geospatial", "https://www.kongsberggeospatial.com", "Drone Technology",
     "Airspace and Drone Mission Software", "Ottawa, ON, Canada", "Dual use"),
    ("AVSS", "https://www.avss.co", "Drone Technology", "Drone Parachute Safety Systems",
     "Dartmouth, NS, Canada", "Commercial"),
    ("Canadian UAVs", "https://www.canadianuavs.com", "Drone Services", "Long-Range BVLOS Inspection",
     "Calgary, AB, Canada", "Commercial"),
    ("ING Robotic Aviation", "https://ingrobotic.com", "Drone Services", "BVLOS Survey and Inspection",
     "Ottawa, ON, Canada", "Dual use"),
    ("Aerium Analytics", "https://www.aerium.ca", "Drone Services", "Aerial Data and Analytics",
     "Calgary, AB, Canada", "Commercial"),
    ("Clearpath Robotics", "https://clearpathrobotics.com", "Drone Technology", "Uncrewed Ground Vehicles",
     "Kitchener, ON, Canada", "Other"),
    ("Avidrone Aerospace", "https://www.avidrone.com", "Drone Manufacturing", "Heavy-Lift Cargo Drones",
     "Trenton, ON, Canada", "Commercial"),
]


def create_candidates() -> list[tuple[Company, str]]:
    """Returns (company, suggested segment) pairs; needs_review stays True until approved."""
    current_date = get_current_date()
    return [
        (Company(
            company_id=generate_company_id(name),
            name=name,
            website=website,
            industry_highlevel=industry,
            industry_subcategory=subcategory,
            category="Canadian Drone Company (proposed)",
            location=location,
            date_added=current_date,
            last_validated=current_date,
            drone_segment=segment,
            needs_review=True,
        ), segment)
        for name, website, industry, subcategory, location, segment in CANDIDATES
    ]
