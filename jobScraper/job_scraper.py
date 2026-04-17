import logging
import random
import re
import time
from dataclasses import dataclass
from typing import Dict, List, Optional
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

import requests
from bs4 import BeautifulSoup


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
                "platform": platform
            }

        except Exception as error:
            self.logger.error("Failed to extract job text from %s: %s", job_url, error)
            return {
                "job_url": job_url,
                "title": "",
                "job_text": "",
                "platform": "unknown"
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
            normalized = url.strip()
            if normalized and normalized not in seen:
                seen.add(normalized)
                unique_urls.append(normalized)

        return unique_urls