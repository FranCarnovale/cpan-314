import json
import logging
import random
import re
import time
from datetime import date, datetime
from dataclasses import dataclass
from typing import Dict, List, Optional
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

import requests
from bs4 import BeautifulSoup

# A standalone "City, Region" or "City, Region, Country" line, optionally followed
# by extra detail after a dash or bar ("... - Full-time").
LOCATION_LINE = re.compile(
    r"^(?P<place>[A-Z][\w.'’ -]{1,40}(?:, [A-Z][\w.'’ -]{1,40})?, (?P<last>[A-Z][\w.' ]{1,30}?))"
    r"\s*(?:[-–—|·•(].*)?$"
)

# Lower-cased final parts that confirm a line really is a location.
KNOWN_REGIONS = {
    "canada", "united states", "usa", "us", "u.s.", "united kingdom", "uk", "australia", "remote",
    # Canadian provinces and territories
    "alberta", "british columbia", "manitoba", "new brunswick", "newfoundland and labrador",
    "nova scotia", "ontario", "prince edward island", "quebec", "québec", "saskatchewan",
    "northwest territories", "nunavut", "yukon",
    "ab", "bc", "mb", "nb", "nl", "ns", "on", "pe", "qc", "sk", "nt", "nu", "yt",
    # US states
    "alabama", "alaska", "arizona", "arkansas", "california", "colorado", "connecticut",
    "delaware", "florida", "georgia", "hawaii", "idaho", "illinois", "indiana", "iowa",
    "kansas", "kentucky", "louisiana", "maine", "maryland", "massachusetts", "michigan",
    "minnesota", "mississippi", "missouri", "montana", "nebraska", "nevada", "new hampshire",
    "new jersey", "new mexico", "new york", "north carolina", "north dakota", "ohio",
    "oklahoma", "oregon", "pennsylvania", "rhode island", "south carolina", "south dakota",
    "tennessee", "texas", "utah", "vermont", "virginia", "washington", "west virginia",
    "wisconsin", "wyoming",
    "al", "ak", "az", "ar", "ca", "co", "ct", "de", "fl", "ga", "hi", "id", "il", "in", "ia",
    "ks", "ky", "la", "me", "md", "ma", "mi", "mn", "ms", "mo", "mt", "ne", "nv", "nh", "nj",
    "nm", "ny", "nc", "nd", "oh", "ok", "or", "pa", "ri", "sc", "sd", "tn", "tx", "ut", "vt",
    "va", "wa", "wv", "wi", "wy", "dc",
}

# URL shapes used for a single posting, on hosted job boards and on company sites.
JOB_URL_HINT = re.compile(
    r"gh_jid=|jobs\.lever\.co/[^/]+/[^/?#]+|greenhouse\.io/.+/jobs/\d+|myworkdayjobs\.com/.+/job/|"
    r"ashbyhq\.com/[^/]+/[^/?#]+|/(?:jobs?|career|positions?|openings?|vacanc(?:y|ies)|postings?)/[^/?#]{3,}",
    re.IGNORECASE,
)

# Titles of careers landing pages, which are not postings.
LANDING_TITLE = re.compile(r"^\W*(?:careers?\b|jobs\b|join (?:our|the) team|work with us|open (?:roles|positions))", re.IGNORECASE)


def _page_key(url: str) -> str:
    """Compares pages ignoring scheme, fragment, query string and trailing slash."""
    parsed = urlparse(url.strip())
    return f"{parsed.netloc.lower()}{parsed.path.rstrip('/').lower()}"


def looks_like_job_posting(job_url: str, title: str = "", careers_url: str = "", has_job_schema: bool = False) -> bool:
    """
    True when a scraped page is a single job posting rather than a careers
    landing page or an information page that happens to mention careers.

    A page counts as a posting when it publishes JobPosting data, or when its
    URL has the shape of a single posting. Pages that are only suspected to be
    jobs are rejected: a wrong entry on the job board is worse than a missing one.
    """
    if careers_url and _page_key(job_url) == _page_key(careers_url):
        return False
    if LANDING_TITLE.search(title or ""):
        return False
    if has_job_schema:
        return True
    return bool(JOB_URL_HINT.search(job_url))


@dataclass
class CompanyCareerConfig:
    """
    Stores company career page configuration.
    """
    name: str
    website: str
    careers_url: str


class JobScraper:
    """
    Scrapes careers pages and individual job postings.

    Supported platform types:
    - Lever
    - Greenhouse
    - Workday
    - Custom/static career pages

    Main methods:
    - check_careers_page()
    - extract_job_links()
    - extract_job_text()
    """

    def __init__(
        self,
        user_agent: str = "CPAN314-DroneJobAnalyticsBot/1.0 (+student project)",
        min_delay: float = 2.0,
        max_delay: float = 3.0,
        timeout: int = 20,
        logger: Optional[logging.Logger] = None
    ) -> None:
        self.user_agent = user_agent
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": self.user_agent,
            "Accept-Language": "en-US,en;q=0.9"
        })

        self.min_delay = min_delay
        self.max_delay = max_delay
        self.timeout = timeout
        self.logger = logger or self._build_default_logger()

    def _build_default_logger(self) -> logging.Logger:
        """
        Creates a default logger if none is provided.
        """
        logger = logging.getLogger("job_scraper")

        if not logger.handlers:
            logger.setLevel(logging.INFO)

            console_handler = logging.StreamHandler()
            formatter = logging.Formatter(
                "%(asctime)s - %(levelname)s - %(name)s - %(message)s"
            )
            console_handler.setFormatter(formatter)
            logger.addHandler(console_handler)

        return logger

    def _sleep(self) -> None:
        """
        Adds polite delay between requests.
        """
        delay = random.uniform(self.min_delay, self.max_delay)
        time.sleep(delay)

    def _get_robots_url(self, url: str) -> str:
        """
        Builds robots.txt URL from any page URL.
        """
        parsed = urlparse(url)
        return f"{parsed.scheme}://{parsed.netloc}/robots.txt"

    def _is_allowed_by_robots(self, url: str) -> bool:
        """
        Checks whether the current user agent is allowed to fetch the URL.
        """
        robots_url = self._get_robots_url(url)
        parser = RobotFileParser()

        try:
            parser.set_url(robots_url)
            parser.read()
            allowed = parser.can_fetch(self.user_agent, url)
            self.logger.info("robots.txt check for %s -> %s", url, allowed)
            return allowed
        except Exception as error:
            self.logger.warning(
                "Could not read robots.txt for %s. Reason: %s",
                url,
                error
            )
            return True

    def _request_page(self, url: str) -> requests.Response:
        """
        Sends a GET request after robots.txt check and polite delay.
        """
        self._sleep()

        if not self._is_allowed_by_robots(url):
            raise PermissionError(f"Blocked by robots.txt: {url}")

        response = self.session.get(url, timeout=self.timeout)
        self.logger.info("GET %s -> %s", url, response.status_code)
        response.raise_for_status()
        return response

    def detect_platform(self, url: str, html: str = "") -> str:
        """
        Detects the platform type from URL or page HTML.
        """
        lowered_url = url.lower()
        lowered_html = html.lower()

        if "jobs.lever.co" in lowered_url:
            return "lever"

        if "boards.greenhouse.io" in lowered_url or "greenhouse.io" in lowered_url:
            return "greenhouse"

        if "myworkdayjobs.com" in lowered_url or "workdayjobs.com" in lowered_url:
            return "workday"

        if "jobs.lever.co" in lowered_html:
            return "lever"

        if "greenhouse" in lowered_html:
            return "greenhouse"

        if "workday" in lowered_html:
            return "workday"

        return "custom"

    def check_careers_page(self, careers_url: str) -> bool:
        """
        Verifies that the careers page is accessible.
        """
        try:
            response = self._request_page(careers_url)
            is_accessible = response.status_code == 200 and bool(response.text.strip())
            self.logger.info("Careers page accessible: %s -> %s", careers_url, is_accessible)
            return is_accessible

        except Exception as error:
            self.logger.error("Failed careers page check for %s: %s", careers_url, error)
            return False

    def extract_job_links(self, careers_url: str) -> List[str]:
        """
        Extracts job posting URLs from a careers page.
        """
        try:
            response = self._request_page(careers_url)
            html = response.text
            soup = BeautifulSoup(html, "html.parser")
            platform = self.detect_platform(careers_url, html)

            self.logger.info("Detected platform for %s: %s", careers_url, platform)

            if platform == "lever":
                return self._extract_lever_links(soup)

            if platform == "greenhouse":
                return self._extract_greenhouse_links(soup, careers_url)

            if platform == "workday":
                return self._extract_workday_links(soup, careers_url)

            return self._extract_custom_links(soup, careers_url)

        except Exception as error:
            self.logger.error("Failed to extract job links from %s: %s", careers_url, error)
            return []

    def extract_job_text(self, job_url: str) -> Dict[str, str]:
        """
        Extracts job title and main job posting text from a job URL.
        """
        try:
            response = self._request_page(job_url)
            html = response.text
            soup = BeautifulSoup(html, "html.parser")
            platform = self.detect_platform(job_url, html)

            title = self._extract_title(soup)

            # Read these before extracting text: _extract_custom_text removes
            # <script> tags, which would delete the JSON-LD job data.
            job_schema = self._find_job_posting_schema(soup)
            post_date = self._extract_post_date(soup, job_schema)
            location = self._extract_location(soup, job_schema)

            if platform == "lever":
                job_text = self._extract_lever_text(soup)
            elif platform == "greenhouse":
                job_text = self._extract_greenhouse_text(soup)
            elif platform == "workday":
                job_text = self._extract_workday_text(soup)
            else:
                job_text = self._extract_custom_text(soup)

            cleaned_text = self._clean_text(job_text)

            self.logger.info("Extracted job text from %s", job_url)

            return {
                "job_url": job_url,
                "title": title,
                "job_text": cleaned_text,
                "platform": platform,
                "post_date": post_date,
                "location": location,
                "has_job_schema": bool(job_schema),
            }

        except Exception as error:
            self.logger.error("Failed to extract job text from %s: %s", job_url, error)
            return {
                "job_url": job_url,
                "title": "",
                "job_text": "",
                "platform": "unknown",
                "post_date": "",
                "location": "",
                "has_job_schema": False,
            }

    def _extract_lever_links(self, soup: BeautifulSoup) -> List[str]:
        """
        Extracts Lever job links.
        """
        links = []

        for anchor in soup.select("a[href]"):
            href = anchor.get("href", "").strip()
            if "jobs.lever.co" in href:
                links.append(href)

        return self._deduplicate_urls(links)

    def _extract_greenhouse_links(self, soup: BeautifulSoup, base_url: str) -> List[str]:
        """
        Extracts Greenhouse job links.
        """
        links = []

        for anchor in soup.select("a[href]"):
            href = anchor.get("href", "").strip()
            full_url = urljoin(base_url, href)

            if "/jobs/" in full_url:
                links.append(full_url)

        return self._deduplicate_urls(links)

    def _extract_workday_links(self, soup: BeautifulSoup, base_url: str) -> List[str]:
        """
        Extracts Workday job links.
        """
        links = []

        for anchor in soup.select("a[href]"):
            href = anchor.get("href", "").strip()
            full_url = urljoin(base_url, href)

            if "/job/" in full_url or "/details/" in full_url or re.search(r"_R\d+", full_url):
                links.append(full_url)

        return self._deduplicate_urls(links)

    def _extract_custom_links(self, soup: BeautifulSoup, base_url: str) -> List[str]:
        """
        Extracts likely job links from a custom careers page.
        """
        links = []
        keywords = ("job", "career", "position", "opening", "opportunity", "apply")

        base_domain = urlparse(base_url).netloc

        for anchor in soup.select("a[href]"):
            href = anchor.get("href", "").strip()
            text = anchor.get_text(" ", strip=True).lower()
            full_url = urljoin(base_url, href)

            combined_text = f"{href.lower()} {text}"

            if any(keyword in combined_text for keyword in keywords):
                if urlparse(full_url).netloc == base_domain:
                    links.append(full_url)

        return self._deduplicate_urls(links)

    def _extract_lever_text(self, soup: BeautifulSoup) -> str:
        """
        Extracts job text from Lever job pages.
        """
        selectors = [
            ".posting-page",
            ".posting",
            ".section-wrapper",
            ".content"
        ]
        return self._extract_text_by_selectors(soup, selectors)

    def _extract_greenhouse_text(self, soup: BeautifulSoup) -> str:
        """
        Extracts job text from Greenhouse job pages.
        """
        selectors = [
            "#content",
            ".content",
            ".job-post",
            ".opening"
        ]
        return self._extract_text_by_selectors(soup, selectors)

    def _extract_workday_text(self, soup: BeautifulSoup) -> str:
        """
        Extracts job text from Workday job pages.
        """
        selectors = [
            '[data-automation-id="jobPostingDescription"]',
            "main",
            "article"
        ]
        return self._extract_text_by_selectors(soup, selectors)

    def _extract_custom_text(self, soup: BeautifulSoup) -> str:
        """
        Extracts job text from a general HTML page.
        """
        for tag in soup(["script", "style", "noscript"]):
            tag.decompose()

        main_tag = soup.find("main")
        if main_tag:
            return main_tag.get_text(" ", strip=True)

        article_tag = soup.find("article")
        if article_tag:
            return article_tag.get_text(" ", strip=True)

        body_tag = soup.find("body")
        if body_tag:
            return body_tag.get_text(" ", strip=True)

        return ""

    def _extract_text_by_selectors(self, soup: BeautifulSoup, selectors: List[str]) -> str:
        """
        Tries multiple selectors and returns the first matching text block.
        """
        for selector in selectors:
            node = soup.select_one(selector)
            if node:
                return node.get_text(" ", strip=True)

        return self._extract_custom_text(soup)

    def _find_job_posting_schema(self, soup: BeautifulSoup) -> dict:
        """
        Returns the page's schema.org JobPosting (JSON-LD) as a dict, or {}.
        Applicant tracking systems publish this; it is the most reliable source
        for the posting date and location.
        """
        def walk(node):
            if isinstance(node, list):
                for item in node:
                    yield from walk(item)
            elif isinstance(node, dict):
                yield node
                yield from walk(node.get("@graph", []))

        for script in soup.find_all("script", attrs={"type": "application/ld+json"}):
            try:
                data = json.loads(script.get_text() or "")
            except (ValueError, TypeError):
                continue
            for item in walk(data):
                item_type = item.get("@type", "")
                types = item_type if isinstance(item_type, list) else [item_type]
                if "JobPosting" in types:
                    return item
        return {}

    def _extract_post_date(self, soup: BeautifulSoup, job_schema: Optional[dict] = None) -> str:
        """
        Returns the posting date as YYYY-MM-DD, or "" if the page does not state one.
        Checks the JobPosting schema, <time datetime> tags, then visible
        "Posted on ..." text. Dates in the future are rejected.
        """
        candidates: List[str] = []

        if job_schema and job_schema.get("datePosted"):
            candidates.append(str(job_schema["datePosted"]))

        for tag in soup.find_all("time", attrs={"datetime": True}):
            candidates.append(tag["datetime"])

        page_text = soup.get_text(" ", strip=True)
        posted = re.search(
            r"\b(?:date\s+)?posted(?:\s+on)?\s*:?\s*"
            r"(\d{4}-\d{2}-\d{2}|[A-Z][a-z]{2,8}\.? \d{1,2},? \d{4}|\d{1,2} [A-Z][a-z]{2,8}\.? \d{4})",
            page_text,
            re.IGNORECASE,
        )
        if posted:
            candidates.append(posted.group(1))

        for value in candidates:
            parsed = self._parse_date(value)
            if parsed and parsed <= date.today():
                return parsed.isoformat()

        return ""

    def _parse_date(self, value: str) -> Optional[date]:
        value = value.strip()
        iso = re.match(r"(\d{4})-(\d{2})-(\d{2})", value)
        if iso:
            try:
                return date(int(iso.group(1)), int(iso.group(2)), int(iso.group(3)))
            except ValueError:
                return None

        cleaned = value.replace(",", "").replace(".", "")
        for fmt in ("%B %d %Y", "%b %d %Y", "%d %B %Y", "%d %b %Y"):
            try:
                return datetime.strptime(cleaned, fmt).date()
            except ValueError:
                continue
        return None

    def _extract_location(self, soup: BeautifulSoup, job_schema: Optional[dict] = None) -> str:
        """
        Returns the job location as the page states it ("City, Region, Country"),
        or "" when it is not clearly stated. The parser falls back to keyword
        matching on the body text in that case.
        """
        if job_schema:
            if str(job_schema.get("jobLocationType", "")).upper() == "TELECOMMUTE":
                return "Remote"
            places = job_schema.get("jobLocation") or []
            places = places if isinstance(places, list) else [places]
            for place in places:
                address = place.get("address") if isinstance(place, dict) else None
                if isinstance(address, dict):
                    country = address.get("addressCountry")
                    if isinstance(country, dict):
                        country = country.get("name")
                    parts = [address.get("addressLocality"), address.get("addressRegion"), country]
                    parts = [str(part).strip() for part in parts if part and str(part).strip()]
                    if parts:
                        return ", ".join(parts)

        # Many career pages print the location as its own short line near the
        # title, e.g. "San Mateo, California, United States - Full-time".
        for index, line in enumerate(soup.stripped_strings):
            if index > 400:
                break
            match = LOCATION_LINE.match(line)
            if match and match.group("last").strip().lower() in KNOWN_REGIONS:
                return match.group("place").strip()

        return ""

    def _extract_title(self, soup: BeautifulSoup) -> str:
        """
        Extracts job title from H1 or page title.
        """
        heading = soup.find("h1")
        if heading:
            return self._clean_text(heading.get_text(" ", strip=True))

        title_tag = soup.find("title")
        if title_tag:
            return self._clean_text(title_tag.get_text(" ", strip=True))

        return ""

    def _clean_text(self, text: str) -> str:
        """
        Cleans repeated whitespace.
        """
        return re.sub(r"\s+", " ", text).strip()

    def find_careers_url(self, website: str) -> Optional[str]:
        """
        Discovers the careers page URL from a company's main website.
        Tries common path suffixes first, then falls back to scraping the homepage.
        """
        suffixes = [
            "/careers", "/careers/", "/jobs", "/jobs/",
            "/about/careers", "/about-us/careers",
            "/join-us", "/join-us/", "/work-with-us",
            "/company/careers", "/en/careers",
        ]

        base = website.rstrip("/")
        probe_timeout = (3, 8)  # (connect timeout, read timeout) — fast fail for broken sites

        for suffix in suffixes:
            url = base + suffix
            try:
                response = self.session.get(url, timeout=probe_timeout, allow_redirects=True)
                if response.status_code == 200 and len(response.text.strip()) > 500:
                    self.logger.info("Found careers page at %s", url)
                    return url
            except Exception:
                continue

        # Fall back to scraping homepage for a careers link
        try:
            response = self.session.get(website, timeout=probe_timeout, allow_redirects=True)
            response.raise_for_status()
            soup = BeautifulSoup(response.text, "html.parser")
            career_keywords = ("career", "jobs", "join us", "work with us", "we're hiring")
            base_domain = urlparse(website).netloc

            for anchor in soup.find_all("a", href=True):
                href = anchor.get("href", "").lower()
                text = anchor.get_text(" ", strip=True).lower()
                combined = f"{href} {text}"

                if any(kw in combined for kw in career_keywords):
                    full_url = urljoin(website, anchor["href"])
                    if urlparse(full_url).netloc == base_domain:
                        self.logger.info("Found careers link on homepage: %s", full_url)
                        return full_url
        except Exception as error:
            self.logger.warning("Homepage scrape failed for %s: %s", website, error)

        self.logger.warning("Could not find careers page for %s", website)
        return None

    def _deduplicate_urls(self, urls: List[str]) -> List[str]:
        """
        Removes duplicate URLs while preserving order.
        """
        seen = set()
        unique_urls = []

        for url in urls:
            # A #fragment points inside the same page, so it is not a different job.
            normalized = url.strip().split("#", 1)[0]
            if normalized and normalized not in seen:
                seen.add(normalized)
                unique_urls.append(normalized)

        return unique_urls