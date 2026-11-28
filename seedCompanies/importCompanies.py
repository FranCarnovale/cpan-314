from datetime import datetime
from models.company import Company
# company_id -> (drone_segment, needs_review). Segments are Commercial, Defense,
# Dual use or Other; anything unclear is "Other" and flagged for a person to check.
DRONE_SEGMENTS = {
    "skydio": ("Dual use", False),
    "aerovironment": ("Defense", False),
    "autel_robotics": ("Commercial", False),
    "zipline": ("Commercial", False),
    "matternet": ("Commercial", False),
    "draganfly": ("Dual use", False),
    "drone_delivery_canada": ("Commercial", False),
    "ara_robotics": ("Dual use", False),
    # Confirmed by the stakeholder after Phase II: commercial inspection and
    # delivery plus defence contracts.
    "volatus_aerospace": ("Dual use", False),
    "aeromao": ("Other", True),
    "skyx_systems": ("Commercial", False),
    "indro_robotics": ("Dual use", True),
    "micropilot": ("Other", True),
    "candrone": ("Commercial", False),
    "aurora_aerial": ("Commercial", False),
    "airmatrix": ("Other", True),
    # Confirmed by the stakeholder after Phase II: mostly ocean robotics, kept
    # because some roles work on uncrewed systems.
    "kraken_robotics": ("Other", False),
    "spexi": ("Commercial", False),
    "hydro_quebec": ("Commercial", False),
    "hydro_one": ("Commercial", False),
    "bc_hydro": ("Commercial", False),
}


def generate_company_id(name: str) -> str:
    return name.lower().replace(" ", "_").replace(".", "").replace("-", "_")
 
def get_current_date() -> str:

    return datetime.now().strftime("%Y-%m-%d")
 
def create_companies():
    current_date = get_current_date()
    
    companies = [
        Company(
            company_id=generate_company_id("Skydio"),
            name="Skydio",
            website="https://www.skydio.com",
            industry_highlevel="Drone Manufacturing",
            industry_subcategory="Autonomous Drones",
            category="North American Drone Maker",
            location="Redwood City, CA, USA",
            date_added=current_date,
            last_validated=current_date
        ),
        Company(
            company_id=generate_company_id("AeroVironment"),
            name="AeroVironment",
            website="https://www.avinc.com",
            industry_highlevel="Drone Manufacturing",
            industry_subcategory="Tactical/Defense Drones",
            category="North American Drone Maker",
            location="Simi Valley, CA, USA",
            date_added=current_date,
            last_validated=current_date
        ),
        Company(
            company_id=generate_company_id("Autel Robotics"),
            name="Autel Robotics",
            website="https://www.autelrobotics.com",
            industry_highlevel="Drone Manufacturing",
            industry_subcategory="Commercial/Enterprise Drones",
            category="North American Drone Maker",
            location="Bothell, WA, USA",
            date_added=current_date,
            last_validated=current_date
        ),
        Company(
            company_id=generate_company_id("Zipline"),
            name="Zipline",
            website="https://www.flyzipline.com",
            industry_highlevel="Drone Manufacturing",
            industry_subcategory="Autonomous Delivery",
            category="North American Drone Maker",
            location="South San Francisco, CA, USA",
            date_added=current_date,
            last_validated=current_date
        ),
        Company(
            company_id=generate_company_id("Matternet"),
            name="Matternet",
            website="https://mttr.net",
            industry_highlevel="Drone Manufacturing",
            industry_subcategory="Medical Delivery",
            category="North American Drone Maker",
            location="Mountain View, CA, USA",
            date_added=current_date,
            last_validated=current_date
        ),
        
        # TOP 5 CANADIAN DRONE MAKERS
        Company(
            company_id=generate_company_id("Draganfly"),
            name="Draganfly",
            website="https://draganfly.com",
            industry_highlevel="Drone Manufacturing",
            industry_subcategory="Public Safety/Defense",
            category="Canadian Drone Maker",
            location="Saskatoon, SK, Canada",
            date_added=current_date,
            last_validated=current_date
        ),
        Company(
            company_id=generate_company_id("Drone Delivery Canada"),
            name="Drone Delivery Canada",
            website="https://dronedeliverycanada.com",
            industry_highlevel="Drone Manufacturing",
            industry_subcategory="Autonomous Delivery Logistics",
            category="Canadian Drone Maker",
            location="Vaughan, ON, Canada",
            date_added=current_date,
            last_validated=current_date
        ),
        Company(
            company_id=generate_company_id("ARA Robotics"),
            name="ARA Robotics",
            website="https://www.ara-uas.com",
            industry_highlevel="Drone Manufacturing",
            industry_subcategory="Defense/Commercial RPAS",
            category="Canadian Drone Maker",
            location="Montreal, QC, Canada",
            date_added=current_date,
            last_validated=current_date
        ),
        Company(
            company_id=generate_company_id("Volatus Aerospace"),
            name="Volatus Aerospace",
            website="https://volatusaerospace.com",
            industry_highlevel="Drone Manufacturing",
            industry_subcategory="Full-Service Drone Solutions",
            category="Canadian Drone Maker",
            location="Ontario, Canada",
            date_added=current_date,
            last_validated=current_date
        ),
        Company(
            company_id=generate_company_id("Aeromao"),
            name="Aeromao",
            website="https://aeromao.com",
            industry_highlevel="Drone Manufacturing",
            industry_subcategory="Fixed-Wing UAVs",
            category="Canadian Drone Maker",
            location="Canada",
            date_added=current_date,
            last_validated=current_date
        ),
        
        # ADDITIONAL NOTABLE CANADIAN COMPANIES
        Company(
            company_id=generate_company_id("SkyX Systems"),
            name="SkyX Systems",
            website="https://www.skyx.com",
            industry_highlevel="Drone Manufacturing",
            industry_subcategory="VTOL Inspection Drones",
            category="Canadian Drone Maker",
            location="Markham, ON, Canada",
            date_added=current_date,
            last_validated=current_date
        ),
        Company(
            company_id=generate_company_id("InDro Robotics"),
            name="InDro Robotics",
            website="https://indrorobotics.ca",
            industry_highlevel="Drone Manufacturing",
            industry_subcategory="Aerial/Ground/Marine Robotics",
            category="Canadian Drone Maker",
            location="Victoria, BC, Canada",
            date_added=current_date,
            last_validated=current_date
        ),
        Company(
            company_id=generate_company_id("MicroPilot"),
            name="MicroPilot",
            website="https://www.micropilot.com",
            industry_highlevel="Drone Technology",
            industry_subcategory="UAV Autopilots",
            category="Canadian Drone Maker",
            location="Winkler, MB, Canada",
            date_added=current_date,
            last_validated=current_date
        ),
        Company(
            company_id=generate_company_id("Candrone"),
            name="Candrone",
            website="https://www.candrone.com",
            industry_highlevel="Drone Services",
            industry_subcategory="Distribution/Services",
            category="Canadian Drone Maker",
            location="Burnaby, BC, Canada",
            date_added=current_date,
            last_validated=current_date
        ),
        Company(
            company_id=generate_company_id("Aurora Aerial"),
            name="Aurora Aerial",
            website="https://www.auroraaerial.com",
            industry_highlevel="Drone Manufacturing",
            industry_subcategory="Custom Heavy-Lift Drones",
            category="Canadian Drone Maker",
            location="Canada",
            date_added=current_date,
            last_validated=current_date
        ),
        
        # CANADIAN SERVICE/TECH COMPANIES
        Company(
            company_id=generate_company_id("AirMatrix"),
            name="AirMatrix",
            website="https://www.airmatrix.aero",
            industry_highlevel="Drone Technology",
            industry_subcategory="Traffic Management Software",
            category="Canadian Service/Tech Company",
            location="Toronto, ON, Canada",
            date_added=current_date,
            last_validated=current_date
        ),
        Company(
            company_id=generate_company_id("Kraken Robotics"),
            name="Kraken Robotics",
            website="https://krakenrobotics.com",
            industry_highlevel="Drone Technology",
            industry_subcategory="Subsea/Maritime Robotics",
            category="Canadian Service/Tech Company",
            location="St. John's, NL, Canada",
            date_added=current_date,
            last_validated=current_date
        ),
        Company(
            company_id=generate_company_id("Spexi"),
            name="Spexi",
            website="https://spexi.io",
            industry_highlevel="Drone Services",
            industry_subcategory="Aerial Imagery Provider",
            category="Canadian Service/Tech Company",
            location="Vancouver, BC, Canada",
            date_added=current_date,
            last_validated=current_date
        ),
        
        # TOP 5 UTILITIES WITH DRONE PROGRAMS
        Company(
            company_id=generate_company_id("Hydro-Quebec"),
            name="Hydro-Québec",
            website="https://www.hydroquebec.com",
            industry_highlevel="Utility",
            industry_subcategory="Electric Utility with Drone Program",
            category="Utility with Drone Program",
            location="Quebec, Canada",
            date_added=current_date,
            last_validated=current_date
        ),
        Company(
            company_id=generate_company_id("Hydro One"),
            name="Hydro One",
            website="https://www.hydroone.com",
            industry_highlevel="Utility",
            industry_subcategory="Electric Utility with Drone Program",
            category="Utility with Drone Program",
            location="Ontario, Canada",
            date_added=current_date,
            last_validated=current_date
        ),
        Company(
            company_id=generate_company_id("BC Hydro"),
            name="BC Hydro",
            website="https://www.bchydro.com",
            industry_highlevel="Utility",
            industry_subcategory="Electric Utility with Drone Program",
            category="Utility with Drone Program",
            location="British Columbia, Canada",
            date_added=current_date,
            last_validated=current_date
        ),
    ]

    for company in companies:
        company.drone_segment, company.needs_review = DRONE_SEGMENTS.get(company.company_id, ("Other", True))

    return companies